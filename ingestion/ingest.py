"""Fetch, cache and chunk research for one topic.

Run: uv run python -m ingestion.ingest --topic "obesity weight loss" --limit 25

Raw documents are cached under data/raw/ so the pipeline can be re-run
without hitting the APIs again. Pass --refresh to fetch afresh.

The web interface calls ingest_topic() directly when someone clicks a
disease in the sidebar, so the command line and the page share one pipeline.
"""

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

import config
from ingestion.clinicaltrials import fetch_studies
from ingestion.processor import process_documents
from ingestion.pubmed import fetch_articles
from retrieval.vector_store import HybridRetriever

FETCHERS = {"clinicaltrials": fetch_studies, "pubmed": fetch_articles}

# What a source can fail with: network trouble, an HTTP error, or a reply
# that does not parse. Anything else is a bug and should not be swallowed.
FETCH_ERRORS = (requests.RequestException, ValueError, ET.ParseError)


def slugify(topic: str) -> str:
    """Turn a topic into a safe filename stem."""
    return re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-") or "topic"


def cache_path(source: str, topic: str) -> Path:
    return config.RAW_DIR / f"{source}_{slugify(topic)}.json"


def collect(topic: str, limit: int, sources: list[str], refresh: bool = False) -> list[dict]:
    """Return normalized documents for `topic`, using the cache when possible."""
    documents: list[dict] = []
    for source in sources:
        path = cache_path(source, topic)
        if path.exists() and not refresh:
            fetched = json.loads(path.read_text())
            print(f"  {source}: {len(fetched)} documents from cache")
        else:
            fetched = FETCHERS[source](topic, limit)
            path.write_text(json.dumps(fetched, indent=2))
            print(f"  {source}: {len(fetched)} documents fetched")
        documents.extend(fetched)
    return documents


def chunks_path(topic: str) -> Path:
    """Where a topic's chunks are saved. Its presence marks the topic as ingested."""
    return config.DATA_DIR / f"chunks_{slugify(topic)}.json"


def is_ingested(topic: str) -> bool:
    return chunks_path(topic).exists()


def ingest_topic(
    topic: str,
    limit: int = 25,
    sources: list[str] | None = None,
    refresh: bool = False,
    retriever: HybridRetriever | None = None,
) -> dict:
    """Fetch, chunk and index one topic. Pass retriever=None to chunk only.

    Each source is fetched on its own, so one API being down does not throw
    away what the other returned. Failures come back in "errors" keyed by
    source. The chunks file, which marks the topic as ingested, is written
    only when every source succeeded, so a later attempt retries the one that
    failed (the one that worked is read back from the cache).
    """
    documents: list[dict] = []
    errors: dict[str, str] = {}
    for source in sources or list(FETCHERS):
        try:
            documents.extend(collect(topic, limit, [source], refresh))
        except FETCH_ERRORS as exc:
            errors[source] = str(exc)

    chunks = process_documents(documents)
    if chunks:
        if retriever is not None:
            retriever.add_chunks(chunks)
        if not errors:
            chunks_path(topic).write_text(json.dumps(chunks, indent=2))
    return {"documents": len(documents), "chunks": chunks, "errors": errors}


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest research for one topic.")
    parser.add_argument("--topic", required=True, help="what to search for")
    parser.add_argument("--limit", type=int, default=25, help="documents per source")
    parser.add_argument(
        "--source", choices=[*FETCHERS, "both"], default="both", help="which source to use"
    )
    parser.add_argument("--refresh", action="store_true", help="ignore the cache")
    parser.add_argument(
        "--no-index", action="store_true", help="chunk only, do not add to the search index"
    )
    args = parser.parse_args()

    sources = list(FETCHERS) if args.source == "both" else [args.source]
    print(f'Topic: "{args.topic}"')
    store = None
    if not args.no_index:
        print("Indexing after fetching (the embedding model downloads once on first run)")
        store = HybridRetriever()
    result = ingest_topic(args.topic, args.limit, sources, args.refresh, store)

    chunks = result["chunks"]
    if chunks:
        sizes = [len(c["text"]) for c in chunks]
        print(f"\n{result['documents']} documents produced {len(chunks)} chunks")
        print(f"chunk size: min {min(sizes)}, average {sum(sizes) // len(sizes)}, max {max(sizes)}")
        if not result["errors"]:
            print(f"saved to {chunks_path(args.topic)}")
        if store is not None:
            print(f"search index now holds {store.count()} chunks")
    else:
        print("\nNo documents found for that topic.")

    # A failed source still fails the run, so a deploy build stops rather
    # than shipping with half a topic.
    for source, error in result["errors"].items():
        print(f"\n{source} failed: {error}")
    if result["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
