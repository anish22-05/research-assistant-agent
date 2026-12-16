"""
Offline tests for abstract enrichment (no network, no Neo4j).
Run:  myenv/bin/python -m pytest tests/test_enrichment.py -q
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kg_pipeline.enrichment.abstract_fetcher import (  # noqa: E402
    EnrichResult, arxiv_id_from_key, clean_abstract, doi_from_links,
    normalize_doi, reconstruct_inverted_index, titles_match)
from kg_pipeline.enrichment.enricher import AbstractEnricher  # noqa: E402

LONG = "We study a problem. " * 10        # > 150 chars, counts as a real abstract


# ---------------------------------------------------------------- helpers
def test_arxiv_id_from_dblp_key():
    assert arxiv_id_from_key("journals/corr/abs-2601-19174") == "2601.19174"
    assert arxiv_id_from_key("conf/semweb/LyuLHH20") is None


def test_doi_helpers():
    assert doi_from_links(["https://example.org/x",
                           "https://doi.org/10.1007/ABC_1"]) == "10.1007/abc_1"
    assert normalize_doi("https://doi.org/10.1145/XYZ.") == "10.1145/xyz"


def test_openalex_inverted_index():
    assert reconstruct_inverted_index({"world": [1], "Hello": [0]}) == "Hello world"
    assert reconstruct_inverted_index(None) == ""


def test_clean_abstract_strips_markup():
    assert clean_abstract("<jats:p>Abstract: We &amp; they</jats:p>") == "We & they"


def test_title_guard():
    a = "Rule-Guided Graph Neural Networks for Recommender Systems."
    assert titles_match(a, "Rule-guided graph neural networks for recommender systems")
    assert not titles_match(a, "Graph Neural Networks in Recommender Systems: A Survey")


# --------------------------------------------------------------- enricher
class FakeGraph:
    """Stands in for GraphQueries: an in-memory dict instead of Neo4j."""

    def __init__(self, **paper):
        self.paper = {"id": "p1", "title": "T", "year": "2020", "doi": "",
                      "abstract": "", "tldr": "", "source": "",
                      "status": None, "enriched_at": None, **paper}
        self.saves = 0

    def get_enrichment_state(self, paper_id):
        return dict(self.paper)

    def save_enrichment(self, paper_id, abstract, tldr, doi, source, status):
        self.saves += 1
        if abstract:
            self.paper.update(abstract=abstract, source=source)
        if status is not None:
            self.paper.update(status=status, enriched_at=time.time() * 1000)


class FakeFetcher:
    def __init__(self, result):
        self.result, self.calls = result, 0

    async def fetch(self, *args):
        self.calls += 1
        return self.result


def run(coro):
    return asyncio.run(coro)


def test_found_is_stored_then_served_from_graph():
    g = FakeGraph()
    f = FakeFetcher(EnrichResult(abstract=LONG, source="arxiv"))
    e = AbstractEnricher(g, f)
    assert run(e.ensure_abstract("p1"))["abstract"] == LONG
    run(e.ensure_abstract("p1"))                  # second ask
    assert f.calls == 1 and g.paper["status"] == "found"


def test_not_found_is_remembered():
    g = FakeGraph()
    f = FakeFetcher(EnrichResult())               # nothing found, no errors
    e = AbstractEnricher(g, f)
    run(e.ensure_abstract("p1"))
    run(e.ensure_abstract("p1"))
    assert f.calls == 1 and g.paper["status"] == "not_found"


def test_errors_are_not_cached_as_not_found():
    g = FakeGraph()
    f = FakeFetcher(EnrichResult(errors=["openalex: 429"]))
    e = AbstractEnricher(g, f)
    run(e.ensure_abstract("p1"))
    run(e.ensure_abstract("p1"))
    assert f.calls == 2 and g.paper["status"] is None


def test_existing_abstract_skips_network():
    f = FakeFetcher(EnrichResult(abstract=LONG))
    run(AbstractEnricher(FakeGraph(abstract="already here"), f).ensure_abstract("p1"))
    assert f.calls == 0
