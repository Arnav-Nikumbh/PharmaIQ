#!/usr/bin/env bash
# Render build step. data/ and chroma_db/ are not in the repository, so the
# sales database and the research index are generated here, at deploy time.
set -o errexit

uv sync --frozen --no-dev

uv run --no-sync python -m database.build
# Every disease in ingestion/topics.py, one process each. The running site
# does not load research itself on Render (see LIVE_INGEST in config.py).
uv run --no-sync python -m ingestion.preload
