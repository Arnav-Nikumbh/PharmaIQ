"""Load research on every disease in ingestion/topics.py.

Run: uv run python -m ingestion.preload

render-build.sh runs this at deploy time. Loading while the site is running
needs more memory than Render's free plan has, and anything loaded then is
lost at the next restart, while what the build writes is kept.

Each disease is ingested in a process of its own, so the memory the
embedding model takes is handed back before the next one starts. A disease
that fails is retried (the source that worked is read back from the cache),
and one that keeps failing stops the build rather than shipping without it.
"""

import subprocess
import sys
import time

from ingestion.topics import DISEASES, DOCUMENTS_PER_SOURCE

ATTEMPTS = 3
RETRY_DELAY = 10  # seconds; long enough for a rate limit to ease


def ingest_command(topic: str) -> list[str]:
    return [
        sys.executable, "-m", "ingestion.ingest",
        "--topic", topic, "--limit", str(DOCUMENTS_PER_SOURCE),
    ]


def preload(run=subprocess.run, sleep=time.sleep) -> str | None:
    """Ingest every disease. Return the first one that kept failing, or None."""
    for label, topic in DISEASES.items():
        for attempt in range(1, ATTEMPTS + 1):
            print(f"\n=== {label} (attempt {attempt} of {ATTEMPTS}) ===", flush=True)
            if run(ingest_command(topic)).returncode == 0:
                break
            if attempt < ATTEMPTS:
                sleep(RETRY_DELAY)
        else:
            return label
    return None


def main() -> None:
    failed = preload()
    if failed:
        print(f"\n{failed} failed {ATTEMPTS} times. Stopping.")
        raise SystemExit(1)
    print(f"\nLoaded research on all {len(DISEASES)} diseases.")


if __name__ == "__main__":
    main()
