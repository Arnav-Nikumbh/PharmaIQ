"""Decide what a question needs before any work is done.

The guardrail is folded in here as the "off_topic" route. One model call
decides both whether the question belongs to this assistant and which path
should answer it, instead of paying for two. The same call also rewrites a
follow-up question so that it stands on its own: every later step sees only
the rewritten question, never the conversation.
"""

from agents.parsing import parse_json_object
from database.schema import CATEGORIES

ROUTES = ("research", "sql", "cross", "off_topic")
DEFAULT_ROUTE = "cross"

# Only the last few turns are sent, each answer cut short. That is enough to
# resolve "it" or "those products", and keeps a long conversation from
# growing every routing call.
HISTORY_TURNS = 3
HISTORY_ANSWER_CHARS = 500

OFF_TOPIC_REPLY = (
    "I can help with pharmaceutical research and commercial questions about our "
    "products, sales and territories. Ask me something in that area and I will "
    "look it up."
)

SYSTEM_PROMPT = """Decide what a user's question needs. Reply with JSON only:
{{"route": "<one of research, sql, cross, off_topic>", "question": "<the question, standing on its own>"}}

Two sources can answer questions:
- The research library: published papers and clinical trials about diseases
  and their treatments.
- Our company database: our own products (name, therapy area, price, whether
  discontinued), our customers in the USA and India, their orders and what we
  sold, our sales reps, regions and territories. Every product belongs to one
  therapy area: {areas}.

Routes:
- research: answerable from the research alone.
  Example: "what do recent trials say about weight loss treatments?"
- sql: answerable from our company database alone.
  Examples: "which territories sold the most last quarter?",
  "what products do we have?", "which of our products are discontinued?"
- cross: needs the research first, then uses it to decide what to look up
  in our company database. Example: "which treatments look promising, and how
  are our matching products selling?"
- off_topic: clearly nothing to do with health, medicine, research, or our
  company and its products, customers or sales.
  Example: "what is the weather today?"

Any question about "our company", "we", "us" or "our" products, customers or
sales is about the company database, so it is never off_topic. If you are not
sure whether a question is off_topic, it is not. When a question could be
either research or cross, choose cross.

The conversation so far may come before the question. If the question refers
back to it ("it", "that disease", "those products"), rewrite the question so
it names what it refers to. Otherwise repeat the question unchanged."""


def _turns(history: list[dict] | None) -> str:
    lines = []
    for turn in (history or [])[-HISTORY_TURNS:]:
        # The source list adds nothing to what a follow-up refers to.
        answer = turn.get("answer", "").split("\n\nSources\n", 1)[0].strip()
        if len(answer) > HISTORY_ANSWER_CHARS:
            answer = answer[:HISTORY_ANSWER_CHARS].rstrip() + "..."
        lines.append(f"User: {turn.get('question', '')}\nAssistant: {answer}")
    return "\n\n".join(lines)


def classify(question: str, llm, history: list[dict] | None = None) -> tuple[str, str]:
    """Return the route, one of ROUTES, and the question rewritten to stand alone.

    The route falls back to 'cross' when the reply makes no sense. Without any
    history there is nothing to resolve, so the question is kept as asked.
    """
    earlier = _turns(history)
    user = (
        f"The conversation so far:\n\n{earlier}\n\nThe question: {question}"
        if earlier else question
    )
    reply = llm.invoke([
        {"role": "system", "content": SYSTEM_PROMPT.format(
            areas=", ".join(name for name, _ in CATEGORIES))},
        {"role": "user", "content": user},
    ])
    parsed = parse_json_object(reply.content) or {}
    route = str(parsed.get("route", "")).strip().lower()
    route = route if route in ROUTES else DEFAULT_ROUTE

    standalone = str(parsed.get("question") or "").strip()
    if not earlier or not standalone:
        standalone = question
    return route, standalone
