"""Routing, context extraction and synthesis. Stub LLM, real database."""

import pytest

from agents.parsing import parse_json_object
from agents.supervisor import ROUTES, classify
from agents.synthesis_agent import synthesize
from agents.context_extractor import extract_context
from database.db_manager import DBManager, build_database


class StubLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def invoke(self, messages):
        self.prompts.append(messages)
        reply = self.replies.pop(0) if self.replies else ""
        return type("Reply", (), {"content": reply})()


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("ctx") / "test.db"
    build_database(path)
    return DBManager(path)


# --- tolerant JSON parsing -------------------------------------------------

def test_parse_json_object_reads_plain_json():
    assert parse_json_object('{"a": 1}') == {"a": 1}


def test_parse_json_object_ignores_surrounding_prose():
    assert parse_json_object('Sure! {"a": 1} hope that helps') == {"a": 1}


def test_parse_json_object_reads_a_fenced_block():
    assert parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}


def test_parse_json_object_returns_none_when_there_is_no_object():
    assert parse_json_object("no json at all") is None


# --- supervisor ------------------------------------------------------------

def test_classify_returns_the_route_the_model_chose():
    route, _ = classify("what does research say?", StubLLM('{"route": "research"}'))
    assert route == "research"


def test_classify_accepts_every_known_route():
    for route in ROUTES:
        assert classify("q", StubLLM('{"route": "%s"}' % route))[0] == route


def test_an_unknown_route_falls_back_to_cross():
    assert classify("q", StubLLM('{"route": "banana"}'))[0] == "cross"


def test_unparseable_output_falls_back_to_cross():
    assert classify("q", StubLLM("I think this is a data question"))[0] == "cross"


LUNG = [{"question": "What is the current research on lung cancer?",
         "answer": "Trials are testing radiation therapy [1].\n\nSources\n[1] A trial"}]


def test_without_history_the_question_is_kept_as_asked():
    llm = StubLLM('{"route": "sql", "question": "something the model made up"}')
    assert classify("what products do we have?", llm) == ("sql", "what products do we have?")
    assert llm.prompts[0][1]["content"] == "what products do we have?"


def test_a_follow_up_is_rewritten_using_the_conversation():
    llm = StubLLM('{"route": "sql", "question": "Do we have products for lung cancer?"}')
    route, question = classify("Do we have any product related to it??", llm, LUNG)
    assert (route, question) == ("sql", "Do we have products for lung cancer?")
    sent = llm.prompts[0][1]["content"]
    assert "What is the current research on lung cancer?" in sent
    assert "Do we have any product related to it??" in sent


def test_a_missing_rewrite_falls_back_to_the_question():
    route, question = classify("and in India?", StubLLM('{"route": "sql"}'), LUNG)
    assert question == "and in India?"


def test_only_recent_turns_reach_the_router_without_their_source_lists():
    turns = [{"question": f"question {i}", "answer": "x" * 2000 + "\n\nSources\n[1] S"}
             for i in range(5)]
    llm = StubLLM('{"route": "research"}')
    classify("next", llm, turns)
    sent = llm.prompts[0][1]["content"]
    assert "question 1" not in sent and "question 2" in sent and "question 4" in sent
    assert "Sources" not in sent
    assert "x" * 600 not in sent


def test_the_router_knows_our_products_are_in_scope():
    llm = StubLLM('{"route": "sql"}')
    classify("what products does our company have??", llm)
    rules = llm.prompts[0][0]["content"]
    assert "what products do we have?" in rules
    assert "never off_topic" in rules
    assert "Cancer Care" in rules and "Respiratory" in rules


# --- context extraction ----------------------------------------------------

CHUNKS = [{
    "chunk_id": "pubmed:1:0",
    "text": "Weight loss therapies showed positive outcomes in obesity.",
    "metadata": {"source": "pubmed", "document_id": "1", "title": "T"},
}]

EXTRACTED = """{
  "entities": {"therapy": ["semaglutide"], "condition": ["obesity"],
               "product_class": ["Weight Management"], "regions": []},
  "insights": ["positive weight loss outcomes"]
}"""


def test_extracted_entities_are_returned(db):
    context = extract_context(CHUNKS, StubLLM(EXTRACTED), db)
    assert context["entities"]["condition"] == ["obesity"]
    assert context["insights"] == ["positive weight loss outcomes"]


def test_a_therapy_area_present_in_the_database_is_matched(db):
    context = extract_context(CHUNKS, StubLLM(EXTRACTED), db)
    assert "Weight Management" in context["matched"]["categories"]


def test_an_invented_therapy_area_is_not_matched(db):
    reply = '{"entities": {"product_class": ["Teleportation Therapy"]}, "insights": []}'
    context = extract_context(CHUNKS, StubLLM(reply), db)
    assert context["matched"]["categories"] == []
    assert "Teleportation Therapy" in context["unmatched"]


def test_matching_ignores_case(db):
    reply = '{"entities": {"product_class": ["weight management"]}, "insights": []}'
    context = extract_context(CHUNKS, StubLLM(reply), db)
    assert context["matched"]["categories"] == ["Weight Management"]


def test_no_chunks_means_an_empty_context_and_no_model_call(db):
    llm = StubLLM(EXTRACTED)
    context = extract_context([], llm, db)
    assert context["entities"] == {}
    assert llm.prompts == []


def test_unparseable_extraction_returns_an_empty_context(db):
    context = extract_context(CHUNKS, StubLLM("sorry, no idea"), db)
    assert context["entities"] == {}
    assert context["matched"]["categories"] == []


# --- synthesis -------------------------------------------------------------

RAG = {"answer": "Research says weight therapies work [1].",
       "citations": [{"number": 1, "source": "pubmed", "document_id": "1",
                      "title": "A study", "url": "https://example.test/1"}]}
SQL = {"sql": "SELECT 1", "results": [{"Region": "North", "Sales": 100}], "error": None}


def test_synthesis_passes_both_sources_to_the_model():
    llm = StubLLM("Final answer")
    synthesize("q", RAG, SQL, llm)
    prompt = str(llm.prompts[0])
    assert "Research says weight therapies work" in prompt
    assert "North" in prompt


def test_synthesis_appends_the_source_list():
    result = synthesize("q", RAG, SQL, StubLLM("Final answer"))
    assert "Final answer" in result
    assert "https://example.test/1" in result


def test_synthesis_without_citations_adds_no_source_list():
    result = synthesize("q", {"answer": "x", "citations": []}, SQL, StubLLM("Final answer"))
    assert "Sources" not in result


def test_synthesis_reports_a_failed_query_honestly():
    failed = {"sql": "SELECT bad", "results": [], "error": "no such column: bad"}
    llm = StubLLM("Final answer")
    synthesize("q", RAG, failed, llm)
    assert "no such column" in str(llm.prompts[0])


def test_synthesis_strips_em_dashes_from_the_final_answer():
    result = synthesize("q", RAG, SQL, StubLLM("North — the leader"))
    assert "—" not in result


def test_synthesis_forbids_unsupported_claims():
    llm = StubLLM("Final answer")
    synthesize("q", RAG, SQL, llm)
    rules = llm.prompts[0][0]["content"]
    assert "Every statement must be supported by the research or the data" in rules
    assert "not for speculation" in rules


def test_the_real_category_names_are_given_to_the_model(db):
    llm = StubLLM(EXTRACTED)
    extract_context(CHUNKS, llm, db)
    rules = llm.prompts[0][0]["content"]
    assert "- Diabetes Care" in rules
    assert "- Heart Health" in rules
    assert "do not reword one" in rules


def test_the_question_is_given_to_the_model_when_supplied(db):
    llm = StubLLM(EXTRACTED)
    extract_context(CHUNKS, llm, db, question="how are diabetes products selling?")
    assert "how are diabetes products selling?" in llm.prompts[0][1]["content"]


def test_extraction_works_without_a_question(db):
    context = extract_context(CHUNKS, StubLLM(EXTRACTED), db)
    assert context["matched"]["categories"] == ["Weight Management"]


def test_synthesis_states_the_true_row_count():
    many = {"sql": "SELECT 1", "error": None,
            "results": [{"ProductID": i} for i in range(60)]}
    llm = StubLLM("Final answer")
    synthesize("q", RAG, many, llm)
    sent = llm.prompts[0][1]["content"]
    assert "returned 60 rows" in sent
    assert "Only the first 30 are shown" in sent


def test_synthesis_does_not_claim_truncation_when_there_is_none():
    few = {"sql": "SELECT 1", "error": None, "results": [{"ProductID": 1}]}
    llm = StubLLM("Final answer")
    synthesize("q", RAG, few, llm)
    sent = llm.prompts[0][1]["content"]
    assert "returned 1 rows" in sent
    assert "Only the first" not in sent


def test_synthesis_sends_at_most_thirty_rows():
    many = {"sql": "SELECT 1", "error": None,
            "results": [{"ProductID": i} for i in range(60)]}
    llm = StubLLM("Final answer")
    synthesize("q", RAG, many, llm)
    sent = llm.prompts[0][1]["content"]
    assert '"ProductID": 29' in sent
    assert '"ProductID": 30' not in sent


def test_a_research_only_answer_has_no_data_section():
    llm = StubLLM("Final answer")
    synthesize("q", RAG, None, llm)
    system, user = llm.prompts[0][0]["content"], llm.prompts[0][1]["content"]
    assert "What the research says" in system
    assert "What our data shows" not in system
    assert "database" not in user


def test_a_data_only_answer_has_no_research_section():
    llm = StubLLM("Final answer")
    synthesize("q", None, SQL, llm)
    system, user = llm.prompts[0][0]["content"], llm.prompts[0][1]["content"]
    assert "What the research says" not in system
    assert "What our data shows" in system
    assert "research said" not in user


def test_a_combined_answer_has_all_three_sections():
    llm = StubLLM("Final answer")
    synthesize("q", RAG, SQL, llm)
    system = llm.prompts[0][0]["content"]
    for heading in ("What the research says", "What our data shows", "What this suggests"):
        assert heading in system


def test_lenticular_citations_in_the_final_answer_become_plain():
    result = synthesize("q", RAG, SQL, StubLLM("Weight therapies work 【1】."))
    assert "【" not in result
    assert "work [1]." in result


def test_synthesis_is_told_to_disclose_sampling():
    llm = StubLLM("Final answer")
    synthesize("q", RAG, SQL, llm)
    rules = llm.prompts[0][0]["content"]
    assert "say how many rows there are in total" in rules
