from rag.retriever import retrieve
from llm.ollama_client import generate


# Minimum similarity score a retrieved chunk must have to be treated
# as genuinely relevant. Below this, we don't trust it enough to build
# an answer from it. This is a starting point based on the retrieval
# behavior already verified in Phase 12 File 3 -- it can be tuned
# later based on real usage.
MIN_RELEVANCE_SCORE = 0.5

DISCLAIMER = (
    "This answer is generated from MediOrchestrate's own project "
    "documentation only. It is not medical advice and does not "
    "describe any specific patient."
)


def _error(error_type: str, message: str) -> dict:
    return {
        "status": "error",
        "error_type": error_type,
        "message": message,
    }


def _build_system_prompt() -> str:
    return (
        "You are a documentation assistant for a hospital "
        "care-coordination system called MediOrchestrate.\n"
        "You must answer the user's question using ONLY the context "
        "provided below. Do not use any outside knowledge, and do not "
        "guess.\n"
        "If the provided context does not contain enough information "
        "to answer the question, respond with exactly: "
        "\"Insufficient information is available in the provided "
        "documentation.\"\n"
        "Do not provide medical advice, diagnosis, or treatment "
        "recommendations. Do not discuss any specific patient.\n"
        "Keep your answer concise and based strictly on the context."
    )


def _build_user_prompt(question: str, chunks: list) -> str:
    context_blocks = []
    for chunk in chunks:
        context_blocks.append(
            f"[Source: {chunk['source']} - {chunk['heading']}]\n{chunk['text']}"
        )

    context_text = "\n\n".join(context_blocks)

    return (
        f"Context:\n{context_text}\n\n"
        f"Question: {question}"
    )


def answer_knowledge_question(question: str, top_k: int = 3) -> dict:
    """
    Answer a general knowledge/documentation question using RAG:
    retrieve relevant chunks from rag/retriever.py, then ask the local
    LLM to answer using ONLY that retrieved text.

    Returns one of:
      {"status": "answered", "answer": ..., "sources": [...], "disclaimer": ...}
      {"status": "no_relevant_context", "message": ...}
      {"status": "llm_unavailable", "message": ...}
      {"status": "error", "error_type": ..., "message": ...}

    Never calls the database, any tool, any operational agent, or the
    Orchestrator. Never lets the LLM answer from outside the retrieved
    context -- if nothing sufficiently relevant is found, the LLM is
    not even called.
    """

    if not question or not isinstance(question, str) or not question.strip():
        return _error("invalid_question", "No question text was provided.")

    # -----------------------------
    # 1. Retrieve relevant chunks
    # -----------------------------

    retrieval_result = retrieve(question, top_k=top_k)

    if retrieval_result["status"] == "llm_unavailable":
        return {
            "status": "llm_unavailable",
            "message": retrieval_result.get("message", "The local LLM is unavailable."),
        }

    if retrieval_result["status"] != "ok":
        return _error(
            "retrieval_failed",
            retrieval_result.get("message", "Retrieval failed for an unknown reason."),
        )

    relevant_chunks = [
        chunk for chunk in retrieval_result["results"]
        if chunk["score"] >= MIN_RELEVANCE_SCORE
    ]

    # -----------------------------
    # 2. Fail safely if nothing relevant was found --
    #    do NOT call the LLM at all in this case, since there would
    #    be nothing grounded to constrain its answer.
    # -----------------------------

    if not relevant_chunks:
        return {
            "status": "no_relevant_context",
            "message": (
                "No sufficiently relevant information was found in the "
                "project documentation for this question."
            ),
        }

    # -----------------------------
    # 3. Build a strictly context-bound prompt and call the LLM
    # -----------------------------

    system_prompt = _build_system_prompt()
    user_prompt = _build_user_prompt(question, relevant_chunks)

    generation_result = generate(user_prompt, system=system_prompt)

    if generation_result["status"] in ("unavailable", "error"):
        return {
            "status": "llm_unavailable",
            "message": generation_result.get("message", "The local LLM is unavailable."),
        }

    # -----------------------------
    # 4. Return the answer alongside its cited sources, kept
    #    distinct from the answer text itself (so the caller can
    #    always trace what grounded the response).
    # -----------------------------

    sources = [
        {
            "source": chunk["source"],
            "heading": chunk["heading"],
            "score": chunk["score"],
        }
        for chunk in relevant_chunks
    ]

    return {
        "status": "answered",
        "answer": generation_result["text"],
        "sources": sources,
        "disclaimer": DISCLAIMER,
    }