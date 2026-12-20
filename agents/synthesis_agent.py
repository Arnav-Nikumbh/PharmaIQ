"""Combine research evidence and internal numbers into one answer."""

import json

from agents.text import plain_citations, plain_dashes

# Only this many rows go into the prompt. The count is stated alongside them,
# because a model shown 30 of 60 rows will otherwise report "30 records" as a
# fact about the database.
PROMPT_ROWS = 30

SYSTEM_PROMPT = """You write short business answers for a life-sciences company.

You are given what the research said, what our sales database returned, or both.
Write the answer under these headings, in this order, and no others:

{headings}

Rules:
- Keep the research citation numbers, like [1], exactly as they appear.
- Quote real figures from the data. Never invent one. Round money to two
  decimal places.
- The rows you are shown may be a sample of a larger result. Never state a
  total or a count that is not given to you explicitly. When you were shown a
  sample, say how many rows there are in total and that you are listing only
  some of them.
- Every statement must be supported by the research or the data you were given.
  Do not add background knowledge, market commentary, or an explanation of why
  a pattern exists unless the material says so.
- "What this suggests" is for what follows from the numbers and the research,
  not for speculation. Where a pattern has no explanation in the material, say
  that the reason is not visible in this data.
- If the database query failed, say the numbers were not available and answer
  from the research alone.
- Write plainly. Explain any technical term the first time you use it.
- Do not use em dashes."""


def _sql_block(sql_result: dict | None) -> str:
    if not sql_result:
        return "No database query was run."
    if sql_result.get("error"):
        return f"The database query failed: {sql_result['error']}"
    rows = sql_result.get("results") or []
    if not rows:
        return "The database query returned no rows."

    shown = rows[:PROMPT_ROWS]
    header = f"The query returned {len(rows)} rows."
    if len(rows) > len(shown):
        header += (
            f" Only the first {len(shown)} are shown below. Do not describe the"
            " number of rows shown as though it were the total."
        )
    return f"{header}\n{json.dumps(shown, indent=2, default=str)}"


def _sources(citations: list[dict]) -> str:
    lines = [
        f"[{c['number']}] {c.get('title', '')} ({c.get('source', '')} {c.get('document_id', '')})"
        f" {c.get('url', '')}".rstrip()
        for c in citations
    ]
    return "\n\nSources\n" + "\n".join(lines)


def _headings(research: bool, data: bool) -> str:
    """Only the sections there is material for.

    Told to use "only the headings that apply", the model still wrote "What
    our data shows: no database query was run" under research-only answers.
    """
    headings = []
    if research:
        headings.append("What the research says")
    if data:
        headings.append("What our data shows")
    headings.append("What this suggests")
    return "\n".join(headings)


def synthesize(question: str, rag_result: dict | None, sql_result: dict | None, llm) -> str:
    """Write the final answer and append the source list."""
    rag_result = rag_result or {}
    research = rag_result.get("answer")

    parts = [f"Question: {question}"]
    if research:
        parts.append(f"What the research said:\n{research}")
    if sql_result or not research:
        parts.append(f"What the database returned:\n{_sql_block(sql_result)}")
    system = SYSTEM_PROMPT.format(
        headings=_headings(bool(research), bool(sql_result) or not research)
    )
    reply = llm.invoke([
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n".join(parts)},
    ])

    answer = plain_citations(plain_dashes(reply.content.strip()))
    citations = rag_result.get("citations") or []
    return answer + _sources(citations) if citations else answer
