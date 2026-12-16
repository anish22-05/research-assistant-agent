"""
enricher.py - decides WHEN to fetch an abstract and stores the result in Neo4j.

This is the feedback loop: the first time anyone asks about a paper with no
abstract, we look it up (abstract_fetcher.py) and write it onto the Paper
node. Every later request, and every neighbour lookup in Tier 2 summaries,
then finds it in the graph with no network call.

Rules:
  * abstract already stored          -> use it, no network
  * tried recently and NOT found     -> don't ask the APIs again for 30 days
  * lookup failed (timeout, 429, ..) -> store nothing negative; retry next time
  * lookup slower than the timeout   -> answer without it, but let the lookup
                                         finish in the background and store it
"""
from __future__ import annotations

import asyncio
import logging
import time

from .abstract_fetcher import AbstractFetcher

logger = logging.getLogger(__name__)

RETRY_NOT_FOUND_DAYS = 30


class AbstractEnricher:
    def __init__(self, graph, fetcher: AbstractFetcher, timeout: float = 12.0):
        self.graph = graph            # GraphQueries
        self.fetcher = fetcher
        self.timeout = timeout
        self._inflight: dict[str, asyncio.Task] = {}   # one lookup per paper at a time

    def _recently_not_found(self, state: dict) -> bool:
        if state.get("status") != "not_found" or not state.get("enriched_at"):
            return False
        age_ms = time.time() * 1000 - state["enriched_at"]
        return age_ms < RETRY_NOT_FOUND_DAYS * 86_400_000

    async def ensure_abstract(self, paper_id: str) -> dict:
        """Return the paper's enrichment state, fetching the abstract once if missing.
        Keys: abstract, tldr, source, doi, status. Never raises."""
        try:
            state = await asyncio.to_thread(self.graph.get_enrichment_state, paper_id)
        except Exception as e:
            logger.warning("enrichment state read failed for %s: %s", paper_id, e)
            return {}
        if not state:
            return {}
        if (state.get("abstract") or "").strip() or self._recently_not_found(state):
            return state

        task = self._inflight.get(paper_id)
        if task is None:
            task = asyncio.create_task(self._fetch_and_store(paper_id, state))
            self._inflight[paper_id] = task
            task.add_done_callback(lambda _t: self._inflight.pop(paper_id, None))
        try:
            # shield: if we time out, the lookup keeps running and still gets stored
            return await asyncio.wait_for(asyncio.shield(task), self.timeout)
        except asyncio.TimeoutError:
            logger.info("enrichment for %s still running; answering without it", paper_id)
            return state
        except Exception as e:
            logger.warning("enrichment failed for %s: %s", paper_id, e)
            return state

    async def _fetch_and_store(self, paper_id: str, state: dict) -> dict:
        res = await self.fetcher.fetch(paper_id, state.get("title") or "",
                                       state.get("year") or "", state.get("doi") or "")
        if res.found:
            status = "found"
        elif res.errors:
            status = None          # temporary problem: don't remember "not found"
        else:
            status = "not_found"

        if status or res.doi:
            await asyncio.to_thread(self.graph.save_enrichment, paper_id,
                                    res.abstract, res.tldr, res.doi, res.source, status)
        logger.info("enrichment %s -> %s (source=%s, doi=%s, errors=%d)",
                    paper_id, status, res.source or "-", res.doi or "-", len(res.errors))
        return {**state, "abstract": res.abstract or state.get("abstract", ""),
                "tldr": res.tldr or state.get("tldr", ""),
                "source": res.source or state.get("source", ""),
                "doi": res.doi or state.get("doi", ""),
                "status": status or state.get("status")}
