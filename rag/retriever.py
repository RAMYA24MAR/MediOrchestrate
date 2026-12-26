import hashlib
import json
import os
import re
from pathlib import Path

import numpy as np

from llm.ollama_client import embed


# ==========================================
# PATHS
# ==========================================
# Path(__file__).parent gives the folder this file lives in (rag/),
# so these paths work no matter where the project is checked out.

KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"
INDEX_DIR = Path(__file__).parent / "index"
INDEX_PATH = INDEX_DIR / "knowledge_index.json"


SUPPORTED_EXTENSIONS = (".md", ".txt")
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024  # 2 MB


# ==========================================
# 1. LOAD DOCUMENTS
# ==========================================

def _load_documents() -> list:
    """
    Read every .md and .txt file in rag/knowledge/.

    Returns a list of {"source": "<filename>", "text": "<full file text>"}.
    """

    documents = []
    if not KNOWLEDGE_DIR.exists():
        return documents

    for path in sorted(KNOWLEDGE_DIR.iterdir()):
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            text = path.read_text(encoding="utf-8", errors="replace")
            documents.append({"source": path.name, "text": text})

    return documents


def _sanitize_filename(filename: str) -> str:
    base = Path(filename or "").name.strip()
    if not base:
        raise ValueError("Document filename is required.")
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(base).stem).strip("._-")
    ext = Path(base).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext}'. Allowed types: {', '.join(SUPPORTED_EXTENSIONS)}."
        )
    if not stem:
        raise ValueError("Invalid document filename.")
    return f"{stem}{ext}"


def list_documents() -> list:
    """Return metadata for every knowledge document and its indexed chunk count."""
    cached = _load_index()
    chunk_counts = {}
    if cached:
        for chunk in cached.get("chunks", []):
            src = chunk.get("source")
            chunk_counts[src] = chunk_counts.get(src, 0) + 1

    docs = []
    if KNOWLEDGE_DIR.exists():
        for path in sorted(KNOWLEDGE_DIR.iterdir()):
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
                stat = path.stat()
                docs.append({
                    "filename": path.name,
                    "extension": path.suffix.lower(),
                    "size_bytes": stat.st_size,
                    "chunk_count": chunk_counts.get(path.name, 0),
                    "indexed": cached is not None,
                    "modified_at": stat.st_mtime,
                })
    return docs


def get_index_status() -> dict:
    """Inspect index status on disk without calling Ollama."""
    docs = _load_documents()
    if not INDEX_PATH.exists():
        return {
            "status": "missing",
            "document_count": len(docs),
            "chunk_count": 0,
            "is_stale": True,
            "embedding_dimension": None,
        }
    try:
        index_data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {
            "status": "corrupt",
            "document_count": len(docs),
            "chunk_count": 0,
            "is_stale": True,
            "embedding_dimension": None,
        }
    chunks = index_data.get("chunks", [])
    is_stale = index_data.get("source_hash") != _compute_source_hash()
    return {
        "status": "stale" if is_stale else "ready",
        "document_count": len(docs),
        "chunk_count": len(chunks),
        "is_stale": is_stale,
        "embedding_dimension": len(chunks[0]["embedding"]) if chunks and chunks[0].get("embedding") else None,
    }


def save_document(filename: str, content: bytes, reindex: bool = True) -> dict:
    """Validate and save a .md/.txt knowledge document, then optionally reindex."""
    if not content or len(content) == 0:
        raise ValueError("Document content is empty.")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"Document exceeds maximum size of {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB.")

    safe_name = _sanitize_filename(filename)
    KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
    target = (KNOWLEDGE_DIR / safe_name).resolve()
    if KNOWLEDGE_DIR.resolve() not in target.parents:
        raise ValueError("Invalid document path.")

    text = content.decode("utf-8", errors="replace").strip()
    if not text:
        raise ValueError("Document contains no readable text.")

    target.write_text(text, encoding="utf-8")
    index_result = build_index() if reindex else get_index_status()
    return {
        "filename": safe_name,
        "size_bytes": len(content),
        "index": index_result,
    }


def delete_document(filename: str, reindex: bool = True) -> dict:
    """Safely remove a knowledge document and rebuild the vector index."""
    safe_name = _sanitize_filename(filename)
    target = (KNOWLEDGE_DIR / safe_name).resolve()
    if KNOWLEDGE_DIR.resolve() not in target.parents or not target.exists():
        raise FileNotFoundError(f"Knowledge document '{safe_name}' not found.")

    target.unlink()
    remaining = _load_documents()
    if not remaining:
        if INDEX_PATH.exists():
            INDEX_PATH.unlink()
        return {"deleted": safe_name, "index": {"status": "empty", "chunk_count": 0}}
    index_result = build_index() if reindex else get_index_status()
    return {"deleted": safe_name, "index": index_result}


# ==========================================
# 2. CHUNK DOCUMENTS
# ==========================================
# Split each document on markdown "## " headings, so each section
# (e.g. "## Cardiology") becomes its own chunk. This keeps chunks
# small, topically focused, and easy to trace back to a heading.

def _chunk_document(source: str, text: str) -> list:
    """
    Split one document's text into heading-based chunks.

    Returns a list of {"source": ..., "heading": ..., "text": ...}.
    """

    # Split on lines that start with "## " (a level-2 markdown heading).
    # The regex keeps the heading text itself as part of the split.
    sections = re.split(r"(?m)^##\s+(.+)$", text)

    # re.split with a capturing group returns:
    # [text_before_first_heading, heading1, text_after_heading1,
    #  heading2, text_after_heading2, ...]
    chunks = []

    # Anything before the first "## " heading (e.g. the "# Title" line
    # and any intro sentence) becomes one chunk, if it has real content.
    intro_text = sections[0].strip()
    if intro_text:
        # Use the first line (the "# Title") as the heading label.
        title_line = intro_text.splitlines()[0].lstrip("# ").strip()
        chunks.append({
            "source": source,
            "heading": title_line or source,
            "text": intro_text,
        })

    # Remaining items come in pairs: (heading, body_text)
    for i in range(1, len(sections), 2):
        heading = sections[i].strip()
        body = sections[i + 1].strip() if i + 1 < len(sections) else ""

        combined_text = f"{heading}\n{body}".strip()

        if combined_text:
            chunks.append({
                "source": source,
                "heading": heading,
                "text": combined_text,
            })

    return chunks


def _chunk_all_documents() -> list:
    """
    Load and chunk every document in rag/knowledge/.

    Returns a flat list of chunk dicts.
    """

    all_chunks = []

    for document in _load_documents():
        all_chunks.extend(_chunk_document(document["source"], document["text"]))

    return all_chunks


# ==========================================
# SOURCE HASH (used to detect when knowledge
# files have changed since the index was built)
# ==========================================

def _compute_source_hash() -> str:
    combined = "".join(
        document["source"] + document["text"]
        for document in _load_documents()
    )
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()


# ==========================================
# 3. EMBED & BUILD THE INDEX
# ==========================================

def build_index() -> dict:
    """
    Chunk every knowledge document, embed each chunk via
    llm.ollama_client.embed(), and save the result (text + vector +
    metadata) to rag/index/knowledge_index.json.

    Returns:
      {"status": "ok", "chunk_count": N}
      {"status": "llm_unavailable", "message": "..."}
      {"status": "error", "message": "..."}

    Never raises. Only reads from rag/knowledge/ and writes to
    rag/index/ -- never touches the application database.
    """

    chunks = _chunk_all_documents()

    if not chunks:
        return {
            "status": "error",
            "message": f"No knowledge chunks found in {KNOWLEDGE_DIR}.",
        }

    indexed_chunks = []

    for chunk in chunks:
        embed_result = embed(chunk["text"])

        if embed_result["status"] != "ok":
            # Stop immediately -- don't save a half-built, inconsistent
            # index. Pass the embedding failure straight through.
            return embed_result

        indexed_chunks.append({
            "source": chunk["source"],
            "heading": chunk["heading"],
            "text": chunk["text"],
            "embedding": embed_result["embedding"],
        })

    INDEX_DIR.mkdir(parents=True, exist_ok=True)

    index_data = {
        "source_hash": _compute_source_hash(),
        "chunks": indexed_chunks,
    }

    temp_path = INDEX_PATH.with_suffix(".json.tmp")
    temp_path.write_text(json.dumps(index_data), encoding="utf-8")
    os.replace(temp_path, INDEX_PATH)

    return {
        "status": "ok",
        "chunk_count": len(indexed_chunks),
        "document_count": len(_load_documents()),
    }


def _load_index() -> dict:
    """
    Load the cached index from disk, if present and still valid
    (i.e. the knowledge files haven't changed since it was built).

    Returns the index dict, or None if it's missing or stale.
    """

    if not INDEX_PATH.exists():
        return None

    try:
        index_data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None

    if index_data.get("source_hash") != _compute_source_hash():
        return None

    return index_data


def ensure_index() -> dict:
    """
    Load the cached index if it's valid, or build a fresh one if it's
    missing or the knowledge files have changed since it was built.

    Returns the same status shape as build_index().
    """

    cached = _load_index()

    if cached is not None:
        return {"status": "ok", "chunk_count": len(cached["chunks"])}

    return build_index()


# ==========================================
# 4. RETRIEVE (similarity search)
# ==========================================

def _cosine_similarity(vector_a: list, vector_b: list) -> float:
    a = np.array(vector_a)
    b = np.array(vector_b)

    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    if denominator == 0:
        return 0.0

    return float(np.dot(a, b) / denominator)


def retrieve(query: str, top_k: int = 3) -> dict:
    """
    Find the top_k knowledge chunks most similar in meaning to `query`.

    Returns:
      {"status": "ok", "results": [
          {"source": ..., "heading": ..., "text": ..., "score": 0.0-1.0},
          ...
      ]}
      {"status": "llm_unavailable", "message": "..."}
      {"status": "error", "message": "..."}

    Never raises. Read-only against rag/knowledge/ and rag/index/ --
    never touches the application database, never calls any tool or
    agent.
    """

    if not query or not query.strip():
        return {"status": "error", "message": "Query text cannot be empty."}

    index_status = ensure_index()

    if index_status["status"] != "ok":
        return index_status

    index_data = _load_index()

    if index_data is None:
        return {
            "status": "error",
            "message": "Index build reported success but could not be loaded.",
        }

    query_embed_result = embed(query)

    if query_embed_result["status"] != "ok":
        return query_embed_result

    query_vector = query_embed_result["embedding"]

    scored_chunks = []
    for chunk in index_data["chunks"]:
        score = _cosine_similarity(query_vector, chunk["embedding"])
        scored_chunks.append({
            "source": chunk["source"],
            "heading": chunk["heading"],
            "text": chunk["text"],
            "score": score,
        })

    scored_chunks.sort(key=lambda c: c["score"], reverse=True)

    return {"status": "ok", "results": scored_chunks[:top_k]}