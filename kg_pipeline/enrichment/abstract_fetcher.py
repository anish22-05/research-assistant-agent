"""
abstract_fetcher.py - look up a paper's abstract from FREE scholarly APIs.

Only talks to the network; it knows nothing about Neo4j (enricher.py does that).

Order tried, stopping at the first usable abstract:
  1. arXiv            - only for CoRR papers: the arXiv id is inside the DBLP key
                        (journals/corr/abs-2601-19174 -> 2601.19174). No key.
  2.OpenAlex         - by DOI. Abstract arrives as an "inverted index".
  3. Crossref         - by DOI. Abstract in JATS XML; often missing.
If the paper has no DOI yet, an OpenAlex title search finds one, accepted only
when the title matches and the year is within +-1.
Every answer is checked against our title, so a wrong DOI can't store the
abstract of a different paper.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import quote

import httpx
from lxml import etree

logger = logging.getLogger(__name__)

CORR_KEY = re.compile(r"^journals/corr/abs-(\d{4})-(\d{4,5})$")
DOI_PATTERN = re.compile(r"(10\.\d{4,9}/\S+)", re.I)
ATOM = {"a": "http://www.w3.org/2005/Atom"}
MIN_ABSTRACT_CHARS = 150


class RateLimited(Exception):
    """The API answered 429; treat as a temporary failure."""


@dataclass
class EnrichResult:
    abstract: str = ""
    tldr: str = ""
    doi: str = ""
    source: str = ""                      # arxiv | semantic_scholar | openalex | crossref
    errors: list[str] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return bool(self.abstract)


# ---------------------------------------------------------------- pure helpers
def arxiv_id_from_key(key: str) -> Optional[str]:
    """journals/corr/abs-2601-19174 -> '2601.19174' (new-style ids only)."""
    m = CORR_KEY.match(key or "")
    return f"{m.group(1)}.{m.group(2)}" if m else None


def normalize_doi(doi: str) -> str:
    doi = (doi or "").strip()
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", doi, flags=re.I)
    return doi.rstrip(".").lower()


def doi_from_links(links) -> str:
    """First DOI found in DBLP 'ee' links (https://doi.org/10.x/...)."""
    for url in links or []:
        if "doi.org/" in url:
            m = DOI_PATTERN.search(url)
            if m:
                return normalize_doi(m.group(1))
    return ""


def reconstruct_inverted_index(inv: Optional[dict]) -> str:
    """OpenAlex stores {'word': [positions]}; put the words back in order."""
    if not inv:
        return ""
    pos = {i: word for word, idxs in inv.items() for i in idxs}
    return " ".join(pos[i] for i in sorted(pos))


def clean_abstract(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")          # JATS / HTML tags
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^(abstract|summary)[\s.:\-]*", "", text, flags=re.I)
    return text


def is_usable(abstract: str) -> bool:
    return len(abstract) >= MIN_ABSTRACT_CHARS


def _words(title: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (title or "").lower())


def titles_match(a: str, b: str, threshold: float = 0.8) -> bool:
    """Share of words in common, relative to the longer title."""
    wa, wb = set(_words(a)), set(_words(b))
    if not wa or not wb:
        return False
    return len(wa & wb) / max(len(wa), len(wb)) >= threshold


def _year(y) -> Optional[int]:
    try:
        return int(str(y)[:4])
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ throttle
class _Throttle:
    """At most one request per `min_interval` seconds for one API."""

    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def wait(self):
        async with self._lock:
            delay = self._last + self.min_interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()


# ------------------------------------------------------------------- fetcher
class AbstractFetcher:
    def __init__(self, mailto: str = "", s2_api_key: str = "",
                 openalex_api_key: str = "", timeout: float = 8.0):
        ua = "ResearchPaperAssistant/0.1" + (f" (mailto:{mailto})" if mailto else "")
        self.http = httpx.AsyncClient(timeout=timeout, follow_redirects=True,
                                      headers={"User-Agent": ua})
        self.mailto = mailto
        self.s2_key = s2_api_key
        self.oa_key = openalex_api_key
        self._throttle = {
            "s2": _Throttle(1.0),          # free key = 1 request/second
            "arxiv": _Throttle(3.0),       # arXiv asks for 1 request / 3 s
            "openalex": _Throttle(0.2),
            "crossref": _Throttle(0.5),
        }

    async def aclose(self):
        await self.http.aclose()

    async def _get(self, api: str, url: str, params=None, headers=None):
        await self._throttle[api].wait()
        r = await self.http.get(url, params=params, headers=headers)
        if r.status_code == 404:
            return None
        if r.status_code == 429:
            raise RateLimited(f"{api} rate limit")
        r.raise_for_status()
        return r

    # ---- individual sources: each returns {'title','abstract',...} or None
    async def from_semantic_scholar(self, ident: str):
        """ident like 'DOI:10.1145/...' or 'ARXIV:2601.19174'."""
        r = await self._get("s2", f"https://api.semanticscholar.org/graph/v1/paper/{ident}",
                            {"fields": "title,abstract,tldr,externalIds"},
                            {"x-api-key": self.s2_key})
        if r is None:
            return None
        d = r.json()
        return {
            "title": d.get("title") or "",
            "abstract": clean_abstract(d.get("abstract") or ""),
            "tldr": ((d.get("tldr") or {}).get("text") or "").strip(),
            "doi": normalize_doi((d.get("externalIds") or {}).get("DOI") or ""),
        }

    async def from_arxiv(self, arxiv_id: str):
        r = await self._get("arxiv", "https://export.arxiv.org/api/query",
                            {"id_list": arxiv_id})
        if r is None:
            return None
        entry = etree.fromstring(r.content).find("a:entry", ATOM)
        if entry is None or "api/errors" in (entry.findtext("a:id", "", ATOM)):
            return None
        return {
            "title": clean_abstract(entry.findtext("a:title", "", ATOM)),
            "abstract": clean_abstract(entry.findtext("a:summary", "", ATOM)),
        }

    def _oa_params(self, extra: dict) -> dict:
        p = dict(extra)
        if self.oa_key:
            p["api_key"] = self.oa_key
        elif self.mailto:
            p["mailto"] = self.mailto
        return p

    async def from_openalex(self, doi: str):
        r = await self._get("openalex", f"https://api.openalex.org/works/doi:{doi}",
                            self._oa_params({"select": "title,abstract_inverted_index"}))
        if r is None:
            return None
        d = r.json()
        return {
            "title": d.get("title") or "",
            "abstract": clean_abstract(
                reconstruct_inverted_index(d.get("abstract_inverted_index"))),
        }

    async def from_crossref(self, doi: str):
        r = await self._get("crossref",
                            f"https://api.crossref.org/works/{quote(doi, safe='/')}",
                            {"mailto": self.mailto} if self.mailto else None)
        if r is None:
            return None
        m = r.json().get("message", {})
        return {"title": (m.get("title") or [""])[0],
                "abstract": clean_abstract(m.get("abstract") or "")}

    async def find_doi_by_title(self, title: str, year) -> str:
        r = await self._get("openalex", "https://api.openalex.org/works",
                            self._oa_params({"search": " ".join(_words(title)),
                                             "per-page": 3,
                                             "select": "title,doi,publication_year"}))
        if r is None:
            return ""
        want = _year(year)
        for w in r.json().get("results", []):
            got = _year(w.get("publication_year"))
            year_ok = want is None or got is None or abs(want - got) <= 1
            if w.get("doi") and year_ok and titles_match(title, w.get("title") or ""):
                return normalize_doi(w["doi"])
        return ""

    # ---- main entry point
    async def fetch(self, paper_id: str, title: str, year="", doi="") -> EnrichResult:
        res = EnrichResult(doi=normalize_doi(doi))

        async def attempt(name, coro):
            try:
                return await coro
            except (httpx.HTTPError, RateLimited, ValueError, etree.XMLSyntaxError) as e:
                res.errors.append(f"{name}: {type(e).__name__}: {e}")
                logger.info("enrichment %s failed for %s: %s", name, paper_id, e)
                return None

        def accept(source: str, data) -> bool:
            if not data:
                return False
            if data.get("title") and not titles_match(title, data["title"]):
                logger.warning("enrichment %s: title mismatch for %s (%r)",
                               source, paper_id, data["title"])
                return False
            res.tldr = res.tldr or data.get("tldr", "")
            res.doi = res.doi or data.get("doi", "")
            if is_usable(data.get("abstract", "")):
                res.abstract, res.source = data["abstract"], source
                return True
            return False

        arxiv_id = arxiv_id_from_key(paper_id)
        if arxiv_id:
            if self.s2_key and accept("semantic_scholar", await attempt(
                    "semantic_scholar", self.from_semantic_scholar(f"ARXIV:{arxiv_id}"))):
                return res
            if accept("arxiv", await attempt("arxiv", self.from_arxiv(arxiv_id))):
                return res

        if not res.doi:
            res.doi = await attempt("openalex_search", self.find_doi_by_title(title, year)) or ""
        if not res.doi:
            return res

        if self.s2_key and accept("semantic_scholar", await attempt(
                "semantic_scholar", self.from_semantic_scholar(f"DOI:{res.doi}"))):
            return res
        if accept("openalex", await attempt("openalex", self.from_openalex(res.doi))):
            return res
        accept("crossref", await attempt("crossref", self.from_crossref(res.doi)))
        return res
