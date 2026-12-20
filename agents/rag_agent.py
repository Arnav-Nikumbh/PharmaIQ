"""Answer research questions from retrieved documents only.

The agent never answers from the model's own knowledge. If retrieval comes
back empty it says so rather than inventing an answer, which matters in a
domain where a confident wrong answer is worse than no answer.
"""

import re

from agents.text import plain_citations, plain_dashes

# On the cross-source path the user's question also asks about internal sales
# data, which this agent cannot see. Without this it answers "the sources do
# not cover product performance", which is true but useless.
RESEARCH_ONLY = (
    "Ignore any part of the question about our own sales, products, territories "
    "or performance. Another system answers that. Summarise only what the "
    "research says about the treatments and conditions involved."
)

NO_EVIDENCE = (
    "I could not find anything in the research library about that. "
    "Try ingesting research on that topic first."
)

SYSTEM_PROMPT = """You are a research assistant for the life-sciences domain.

Answer using ONLY the numbered sources below. Rules:
- Cite every claim with its source number, like [1] or [2].
- If the sources do not answer the question, say so plainly.
- Never use knowledge that is not in the sources.
- Write plainly. Assume the reader is not a clinician, so explain any
  technical term the first time you use it.
- Do not use em dashes.

Sources:
{context}"""

# [1], and also [1, 3] when a model groups its citations.
_CITED = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def build_context(chunks: list[dict]) -> tuple[str, list[dict]]:
    """Render chunks as numbered sources, one number per document."""
    numbers: dict[str, int] = {}
    citations: list[dict] = []
    blocks: list[str] = []

    for chunk in chunks:
        metadata = chunk.get("metadata", {})
        document_id = metadata.get("document_id", "")
        if document_id not in numbers:
            numbers[document_id] = len(numbers) + 1
            citations.append({
                "number": numbers[document_id],
                "source": metadata.get("source", ""),
                "document_id": document_id,
                "title": metadata.get("title", ""),
                "url": metadata.get("url", ""),
                "date": metadata.get("date", ""),
            })
        blocks.append(f"[{numbers[document_id]}] {chunk.get('text', '')}")

    return "\n\n".join(blocks), citations


def answer_question(
    question: str,
    retriever,
    llm,
    k: int = 6,
    filters: dict | None = None,
    guidance: str | None = None,
) -> dict:
    """Retrieve, answer from what was retrieved, and return the citations used."""
    chunks = retriever.search(question, k=k, filters=filters)
    if not chunks:
        return {"answer": NO_EVIDENCE, "citations": [], "documents": []}

    context, citations = build_context(chunks)
    # The guidance leads and the question follows. Appending it instead leaves
    # the model anchored on the sales half of a cross-source question.
    user = f"{guidance}\n\nThe user asked: {question}" if guidance else question
    reply = llm.invoke([
        {"role": "system", "content": SYSTEM_PROMPT.format(context=context)},
        {"role": "user", "content": user},
    ])
    answer = plain_citations(plain_dashes(reply.content.strip()))

    # Show only the sources the answer actually cited. An uncited answer is not
    # grounded in any particular source, and listing them anyway implies
    # support it never claimed. This matters most when retrieval returns
    # loosely related documents and the answer correctly says nothing relevant
    # was found. Everything retrieved is still returned in "documents" for the
    # interface to show.
    used = {int(n) for group in _CITED.findall(answer) for n in group.split(",")}
    citations = [c for c in citations if c["number"] in used]

    return {"answer": answer, "citations": citations, "documents": chunks}
