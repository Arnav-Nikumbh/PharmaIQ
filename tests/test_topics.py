import re
from pathlib import Path

from ingestion.ingest import slugify
from ingestion.topics import DISEASES, label_for_slug

BUILD_SCRIPT = Path(__file__).parent.parent / "render-build.sh"


def test_every_disease_saves_to_its_own_file():
    slugs = [slugify(topic) for topic in DISEASES.values()]
    assert len(slugs) == len(set(slugs))


def test_the_deploy_build_loads_every_disease():
    # The live site cannot load research itself, so the build must.
    script = BUILD_SCRIPT.read_text()
    assert re.search(r"^uv run .*-m ingestion\.preload$", script, re.MULTILINE)
    assert "--topic" not in script  # no topic listed outside ingestion/topics.py


def test_a_known_topic_is_shown_by_its_disease_name():
    assert label_for_slug(slugify(DISEASES["COPD"])) == "COPD"


def test_any_other_topic_falls_back_to_its_slug():
    assert label_for_slug("glp-1-agonists") == "Glp 1 agonists"
