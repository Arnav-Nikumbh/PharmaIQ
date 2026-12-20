import json

import pytest
import requests

from ingestion import ingest


@pytest.fixture
def fake_source(monkeypatch, tmp_path):
    monkeypatch.setattr(ingest.config, "RAW_DIR", tmp_path)
    calls = []

    def fake_fetch(topic, limit):
        calls.append(topic)
        return [{
            "source": "pubmed", "document_id": "1", "title": "T",
            "text": "body text", "metadata": {"source": "pubmed", "document_id": "1"},
        }]

    monkeypatch.setitem(ingest.FETCHERS, "pubmed", fake_fetch)
    return calls


def test_slugify_makes_a_safe_filename():
    assert ingest.slugify("GLP-1 obesity / weight!") == "glp-1-obesity-weight"


def test_collect_writes_a_cache_file(fake_source, tmp_path):
    ingest.collect("some topic", 5, ["pubmed"])
    cached = json.loads((tmp_path / "pubmed_some-topic.json").read_text())
    assert cached[0]["document_id"] == "1"


def test_collect_reuses_the_cache_instead_of_refetching(fake_source):
    ingest.collect("some topic", 5, ["pubmed"])
    ingest.collect("some topic", 5, ["pubmed"])
    assert len(fake_source) == 1


def test_refresh_forces_a_new_fetch(fake_source):
    ingest.collect("some topic", 5, ["pubmed"])
    ingest.collect("some topic", 5, ["pubmed"], refresh=True)
    assert len(fake_source) == 2


# ingest_topic: the whole pipeline, as the sidebar's disease pills call it.

class RecordingRetriever:
    def __init__(self):
        self.added = []

    def add_chunks(self, chunks):
        self.added.extend(chunks)
        return len(chunks)


def _document(source, document_id):
    return {
        "source": source, "document_id": document_id, "title": f"{source} {document_id}",
        "text": "Inhaled corticosteroids reduce asthma attacks.",
        "metadata": {"source": source, "document_id": document_id},
    }


@pytest.fixture
def two_sources(monkeypatch, tmp_path):
    """Both fetchers faked. Set broken[source] to an exception to make one fail."""
    monkeypatch.setattr(ingest.config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(ingest.config, "DATA_DIR", tmp_path)
    (tmp_path / "raw").mkdir()
    calls = {"pubmed": 0, "clinicaltrials": 0}
    broken = {}
    results = {"pubmed": [_document("pubmed", "11")],
               "clinicaltrials": [_document("clinicaltrials", "NCT01")]}

    def fetcher(source):
        def fetch(topic, limit):
            calls[source] += 1
            if source in broken:
                raise broken[source]
            return results[source]
        return fetch

    for source in calls:
        monkeypatch.setitem(ingest.FETCHERS, source, fetcher(source))
    return {"calls": calls, "broken": broken, "results": results}


def test_ingest_topic_indexes_both_sources_and_marks_the_topic(two_sources):
    store = RecordingRetriever()
    result = ingest.ingest_topic("asthma treatment", 5, retriever=store)

    assert result["documents"] == 2
    assert result["errors"] == {}
    assert {c["metadata"]["source"] for c in store.added} == {"pubmed", "clinicaltrials"}
    assert ingest.is_ingested("asthma treatment")


def test_a_failed_source_keeps_the_other_but_leaves_the_topic_unmarked(two_sources):
    two_sources["broken"]["clinicaltrials"] = requests.ConnectionError("down")
    store = RecordingRetriever()
    result = ingest.ingest_topic("asthma treatment", 5, retriever=store)

    assert set(result["errors"]) == {"clinicaltrials"}
    assert [c["metadata"]["source"] for c in store.added] == ["pubmed"]
    # Unmarked, so clicking the disease again retries it.
    assert not ingest.is_ingested("asthma treatment")


def test_a_retry_refetches_only_the_source_that_failed(two_sources):
    two_sources["broken"]["clinicaltrials"] = requests.ConnectionError("down")
    ingest.ingest_topic("asthma treatment", 5, retriever=RecordingRetriever())
    two_sources["broken"].clear()
    result = ingest.ingest_topic("asthma treatment", 5, retriever=RecordingRetriever())

    assert result["errors"] == {}
    assert two_sources["calls"] == {"pubmed": 1, "clinicaltrials": 2}
    assert ingest.is_ingested("asthma treatment")


def test_nothing_found_indexes_nothing_and_marks_nothing(two_sources):
    two_sources["results"].update(pubmed=[], clinicaltrials=[])
    store = RecordingRetriever()
    result = ingest.ingest_topic("unheard of disease", 5, retriever=store)

    assert result["chunks"] == [] and store.added == []
    assert not ingest.is_ingested("unheard of disease")


def test_a_bug_in_a_fetcher_is_not_swallowed(two_sources):
    two_sources["broken"]["pubmed"] = KeyError("protocolSection")
    with pytest.raises(KeyError):
        ingest.ingest_topic("asthma treatment", 5, retriever=RecordingRetriever())
