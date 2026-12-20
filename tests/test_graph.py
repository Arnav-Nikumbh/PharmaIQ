"""Graph routing tests. Every dependency is stubbed, so no network is used."""

import pytest

from agents.rag_agent import RESEARCH_ONLY
from agents.supervisor import OFF_TOPIC_REPLY
from database.db_manager import DBManager, build_database
from graph import ask, build_graph


class RoutingLLM:
    """Answers each stage by looking at the system prompt it was handed."""

    def __init__(self, route, rewrite=None):
        self.route = route
        self.rewrite = rewrite
        self.seen = []
        self.prompts = []

    def invoke(self, messages):
        system = messages[0]["content"]
        self.seen.append(system.split("\n", 1)[0])
        self.prompts.append(messages)
        if "Decide what a user's question needs" in system:
            content = '{"route": "%s"}' % self.route
            if self.rewrite:
                content = '{"route": "%s", "question": "%s"}' % (self.route, self.rewrite)
        elif "pull out the business entities" in system:
            content = ('{"entities": {"product_class": ["Weight Management"]}, '
                       '"insights": ["works"]}')
        elif "You write SQLite queries" in system:
            content = "SELECT CategoryName FROM Categories LIMIT 2"
        elif "You write short business answers" in system:
            content = "The combined answer."
        else:
            content = "Research says it works [1]."
        return type("Reply", (), {"content": content})()


class StubRetriever:
    def __init__(self):
        self.queries = []

    def search(self, query, k=10, filters=None):
        self.queries.append(query)
        return [{
            "chunk_id": "pubmed:1:0",
            "text": "Weight loss therapies showed positive outcomes.",
            "metadata": {"source": "pubmed", "document_id": "1", "title": "A study",
                         "url": "https://example.test/1"},
        }]


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("graph") / "test.db"
    build_database(path)
    return DBManager(path)


def _run(route, db, question="a question"):
    llm = RoutingLLM(route)
    state = ask(build_graph(StubRetriever(), db, llm), question)
    return state, llm


def test_an_off_topic_question_is_turned_away_without_any_work(db):
    state, llm = _run("off_topic", db)
    assert state["answer"] == OFF_TOPIC_REPLY
    assert state.get("sql_query") is None
    assert len(llm.seen) == 1  # only the supervisor was called


def test_a_research_question_retrieves_but_never_queries_the_database(db):
    state, _ = _run("research", db)
    assert state["documents"]
    assert state.get("sql_query") is None
    assert state["answer"].startswith("The combined answer.")


def test_a_data_question_queries_the_database_but_does_not_retrieve(db):
    state, _ = _run("sql", db)
    assert state.get("documents") is None
    assert state["sql_results"][0]["CategoryName"] == "Weight Management"


def test_a_cross_question_retrieves_then_extracts_then_queries(db):
    state, _ = _run("cross", db)
    assert state["documents"]
    assert state["research_context"]["matched"]["categories"] == ["Weight Management"]
    assert state["sql_results"]
    assert state["sql_error"] is None


def test_the_cross_path_runs_its_stages_in_order(db):
    _, llm = _run("cross", db)
    stages = [s for s in llm.seen]
    assert len(stages) == 5  # supervisor, rag, context, sql, synthesis
    assert "Decide what a user's question needs" in stages[0]
    assert "You write short business answers" in stages[-1]


def test_research_citations_reach_the_final_answer(db):
    state, _ = _run("research", db)
    assert "https://example.test/1" in state["answer"]


def test_a_question_never_sees_the_results_of_the_one_before(db):
    llm = RoutingLLM("research")
    compiled = build_graph(StubRetriever(), db, llm)
    ask(compiled, "what is the research on lung cancer?")
    llm.route = "sql"
    state = ask(compiled, "what products do we have?")
    assert state.get("documents") is None
    assert state.get("research_answer") is None
    assert state.get("citations") is None
    synthesis_input = llm.prompts[-1][1]["content"]
    assert "Research says it works" not in synthesis_input


def test_a_research_question_after_a_data_question_shows_no_old_figures(db):
    llm = RoutingLLM("sql")
    compiled = build_graph(StubRetriever(), db, llm)
    ask(compiled, "what products do we have?")
    llm.route = "research"
    state = ask(compiled, "what is the research on lung cancer?")
    assert state.get("sql_query") is None
    assert "Weight Management" not in llm.prompts[-1][1]["content"]


def test_an_off_topic_reply_carries_no_sources_from_before(db):
    llm = RoutingLLM("research")
    compiled = build_graph(StubRetriever(), db, llm)
    ask(compiled, "what is the research on lung cancer?")
    llm.route = "off_topic"
    state = ask(compiled, "what is the weather?")
    assert state["answer"] == OFF_TOPIC_REPLY
    assert state.get("documents") is None


def test_a_follow_up_is_searched_as_the_router_rewrote_it(db):
    llm = RoutingLLM("research", rewrite="lung cancer radiation trials")
    retriever = StubRetriever()
    history = [{"question": "what is the research on lung cancer?", "answer": "Trials [1]."}]
    state = ask(build_graph(retriever, db, llm), "what about radiation?", history=history)
    assert retriever.queries == ["lung cancer radiation trials"]
    assert state["question"] == "what about radiation?"
    assert state["standalone_question"] == "lung cancer radiation trials"
    assert "what is the research on lung cancer?" in llm.prompts[0][1]["content"]


def test_the_cross_path_tells_the_rag_agent_to_stick_to_research(db):
    _, llm = _run("cross", db)
    sent = [m[1]["content"] for m in llm.prompts]
    assert any(RESEARCH_ONLY in text for text in sent)


def test_a_research_only_question_gets_no_such_guidance(db):
    _, llm = _run("research", db)
    sent = [m[1]["content"] for m in llm.prompts]
    assert not any(RESEARCH_ONLY in text for text in sent)
