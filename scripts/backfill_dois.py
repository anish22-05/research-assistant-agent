"""
backfill_dois.py - one-off: copy DOIs from dblp.xml.gz into Paper.doi in Neo4j.

Why: the import read record['doi'], which the parser never sets, so every
Paper.doi is ''. The DOIs are in the XML's <ee> links.

Safe to stop (Ctrl+C) and re-run: it only fills papers whose doi is empty.
Gentle on a small machine: small write batches with a pause between them,
streaming XML parse (constant memory).

Usage:
  python scripts/backfill_dois.py --dry-run --limit 50000   # parse only, no writes
  python scripts/backfill_dois.py                            # full run
"""
import argparse
import gzip
import sys
import time
from pathlib import Path

from lxml import etree
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from shared.config import NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD          # noqa: E402
from kg_pipeline.enrichment.abstract_fetcher import doi_from_links       # noqa: E402

TAGS = ("article", "inproceedings", "proceedings", "book",
        "incollection", "phdthesis", "mastersthesis")

QUERY = """
UNWIND $rows AS r
MATCH (p:Paper {id: r.key})
WHERE coalesce(p.doi, '') = ''
SET p.doi = r.doi
RETURN count(p) AS updated
"""


def records(xml_path):
    """Yield {'key', 'doi'} for every record that has a doi.org link."""
    with gzip.open(xml_path, "rb") as f:
        for _, el in etree.iterparse(f, events=("end",), tag=TAGS,
                                     recover=True, huge_tree=True):
            key = el.get("key")
            doi = doi_from_links(e.text for e in el.findall("ee") if e.text)
            if key and doi:
                yield {"key": key, "doi": doi}
            el.clear()
            while el.getprevious() is not None:
                del el.getparent()[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", default=str(ROOT / "dblp.xml.gz"))
    ap.add_argument("--batch", type=int, default=2000)
    ap.add_argument("--pause", type=float, default=0.2, help="seconds between batches")
    ap.add_argument("--limit", type=int, default=0, help="stop after N DOIs (0 = all)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    driver = None if args.dry_run else GraphDatabase.driver(
        NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    seen = updated = 0
    batch, t0 = [], time.time()

    def flush():
        nonlocal updated
        if driver and batch:
            with driver.session() as s:
                updated += s.run(QUERY, rows=batch).single()["updated"]
            time.sleep(args.pause)
        batch.clear()

    try:
        for row in records(args.xml):
            batch.append(row)
            seen += 1
            if len(batch) >= args.batch:
                flush()
                if seen % 100_000 < args.batch:
                    print(f"{seen:,} DOIs read, {updated:,} written, "
                          f"{time.time() - t0:.0f}s", flush=True)
            if args.limit and seen >= args.limit:
                break
        flush()
    finally:
        if driver:
            driver.close()
    print(f"done: {seen:,} DOIs read, {updated:,} papers updated, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
