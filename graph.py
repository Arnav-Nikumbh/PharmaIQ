"""The workflow that decides how a question gets answered.

    supervisor ─┬─ off_topic ─────────────────────────► end
                ├─ research ── rag ──────────► synthesis ► end
                ├─ sql ─────────────── sql ─── synthesis ► end
                └─ cross ───── rag ── context ─ sql ─ synthesis ► end

The cross path is the point of the project: what the research turns up
decides what gets looked up in the sales database.

Every question starts from an empty state. The graph used to keep its state
between questions, and a step that did not run on the new question left its
old result behind: a sales question would then be answered alongside the
research from the question before it. The conversation is now passed in by
the caller instead, and only the supervisor reads it.
"""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agents.rag_agent import RESEARCH_ONLY, answer_question
from agents.sql_agent import run_sql
from agents.supervisor import OFF_TOPIC_REPLY, classify
from agents.synthesis_agent import synthesize
from agents.context_extractor import extract_context

RAG_CHUNKS = 6


class State(TypedDict, total=False):
    question: str
    history: list[dict]
    standalone_question: str
    route: str
    documents: list[dict]
    research_answer: str
    research_context: dict
    citations: list[dict]
    sql_query: str
    sql_results: list[dict]
    sql_error: str | None
    answer: str


def _question(state: State) -> str:
    """The question as the supervisor understood it, with any "it" spelled out."""
    return state.get("standalone_question") or state["question"]


def build_graph(retriever, db, llm):
    """Wire the agents into a graph. Dependencies are injected so tests can stub them."""

    def supervisor_node(state: State) -> State:
        route, standalone = classify(state["question"], llm, state.get("history"))
        return {"route": route, "standalone_question": standalone}

    def off_topic_node(state: State) -> State:
        return {"answer": OFF_TOPIC_REPLY}

    def rag_node(state: State) -> State:
        guidance = RESEARCH_ONLY if state["route"] == "cross" else None
        result = answer_question(
            _question(state), retriever, llm, k=RAG_CHUNKS, guidance=guidance
        )
        return {
            "documents": result["documents"],
            "research_answer": result["answer"],
            "citations": result["citations"],
        }

    def context_node(state: State) -> State:
        return {"research_context": extract_context(
            state.get("documents", []), llm, db, question=_question(state)
        )}

    def sql_node(state: State) -> State:
        result = run_sql(
            _question(state), db, llm, research_context=state.get("research_context")
        )
        return {
            "sql_query": result["sql"],
            "sql_results": result["results"],
            "sql_error": result["error"],
        }

    def synthesis_node(state: State) -> State:
        rag_result = None
        if state.get("research_answer"):
            rag_result = {
                "answer": state["research_answer"],
                "citations": state.get("citations", []),
            }
        sql_result = None
        if state.get("sql_query"):
            sql_result = {
                "sql": state["sql_query"],
                "results": state.get("sql_results", []),
                "error": state.get("sql_error"),
            }
        return {"answer": synthesize(_question(state), rag_result, sql_result, llm)}

    graph = StateGraph(State)
    graph.add_node("supervisor", supervisor_node)
    graph.add_node("off_topic", off_topic_node)
    graph.add_node("rag", rag_node)
    graph.add_node("context", context_node)
    graph.add_node("sql", sql_node)
    graph.add_node("synthesis", synthesis_node)

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lambda state: state["route"],
        {"off_topic": "off_topic", "research": "rag", "sql": "sql", "cross": "rag"},
    )
    # After retrieval, a cross-source question carries on into the database.
    graph.add_conditional_edges(
        "rag",
        lambda state: "context" if state["route"] == "cross" else "synthesis",
        {"context": "context", "synthesis": "synthesis"},
    )
    graph.add_edge("context", "sql")
    graph.add_edge("sql", "synthesis")
    graph.add_edge("off_topic", END)
    graph.add_edge("synthesis", END)

    return graph.compile()


def ask(compiled_graph, question: str, history: list[dict] | None = None) -> State:
    """Run one question through the graph and return its finished state.

    history holds the earlier turns of the conversation, oldest first, as
    {"question": ..., "answer": ...} dicts. The supervisor uses it to work out
    what a follow-up such as "do we sell anything for it?" refers to.
    """
    return compiled_graph.invoke({"question": question, "history": history or []})
