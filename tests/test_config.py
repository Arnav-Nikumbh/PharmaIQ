from config import live_ingest_enabled


def test_loading_from_the_page_is_on_by_default_locally():
    assert live_ingest_enabled({})


def test_loading_from_the_page_is_off_on_render():
    # Render sets RENDER=true; a load there runs out of memory.
    assert not live_ingest_enabled({"RENDER": "true"})


def test_live_ingest_overrides_either_way():
    assert live_ingest_enabled({"RENDER": "true", "LIVE_INGEST": "true"})
    assert not live_ingest_enabled({"LIVE_INGEST": "false"})
