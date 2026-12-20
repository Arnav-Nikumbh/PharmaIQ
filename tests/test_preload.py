from types import SimpleNamespace

from ingestion import preload
from ingestion.topics import DISEASES, DOCUMENTS_PER_SOURCE


class FakeRun:
    """Stands in for subprocess.run. fail[topic] = how many times it fails first."""

    def __init__(self, fail=None):
        self.fail = dict(fail or {})
        self.topics = []

    def __call__(self, command):
        topic = command[command.index("--topic") + 1]
        self.topics.append(topic)
        if self.fail.get(topic, 0) > 0:
            self.fail[topic] -= 1
            return SimpleNamespace(returncode=1)
        return SimpleNamespace(returncode=0)


def test_every_disease_is_ingested_once_in_its_own_process():
    run = FakeRun()
    assert preload.preload(run=run, sleep=lambda s: None) is None
    assert run.topics == list(DISEASES.values())


def test_each_process_runs_the_ingest_command_with_the_pill_limit():
    command = preload.ingest_command("asthma treatment")
    assert command[1:3] == ["-m", "ingestion.ingest"]
    assert command[command.index("--limit") + 1] == str(DOCUMENTS_PER_SOURCE)


def test_a_failed_disease_is_retried_after_a_pause():
    asthma = DISEASES["Asthma"]
    run, pauses = FakeRun(fail={asthma: 1}), []
    assert preload.preload(run=run, sleep=pauses.append) is None
    assert run.topics.count(asthma) == 2
    assert pauses == [preload.RETRY_DELAY]


def test_a_disease_that_keeps_failing_stops_the_build():
    asthma = DISEASES["Asthma"]
    run = FakeRun(fail={asthma: preload.ATTEMPTS})
    assert preload.preload(run=run, sleep=lambda s: None) == "Asthma"
    assert run.topics.count(asthma) == preload.ATTEMPTS
    # Nothing after it was attempted: the build stops here.
    assert run.topics[-1] == asthma
