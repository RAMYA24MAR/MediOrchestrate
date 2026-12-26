import json
import os
import urllib.error
import urllib.request

from dotenv import load_dotenv


# ==========================================
# Load environment variables from .env
# ==========================================

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")

# Reasonable timeout for a local model call.
REQUEST_TIMEOUT_SECONDS = 120
def generate(
    prompt: str,
    system: str = None,
    temperature: float = None,
    json_mode: bool = False,
) -> dict:
    """
    Call the local Ollama REST API (/api/generate) with the given
    prompt and optional system instruction.

    Optional parameters:
      temperature: sampling temperature (e.g. 0 for deterministic output).
      json_mode:   when True, sets Ollama format="json".

    Returns one of:
      {"status": "ok", "text": "..."}
      {"status": "unavailable", "message": "..."}   -- Ollama unreachable
      {"status": "error", "message": "..."}          -- any other failure

    Never raises. Does not access the database, call any agent, or
    call the Orchestrator. Reads only OLLAMA_BASE_URL and
    OLLAMA_MODEL from the environment -- nothing is hardcoded.
    """

    url = f"{OLLAMA_BASE_URL.rstrip('/')}/api/generate"

    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
    }

    if system:
        payload["system"] = system

    if temperature is not None:
        payload["options"] = {"temperature": temperature}

    if json_mode:
        payload["format"] = "json"

    request_body = json.dumps(payload).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=request_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            raw_body = response.read().decode("utf-8")

    except urllib.error.URLError as error:
        # Covers connection refused, DNS failure, timeout, etc. --
        # i.e. Ollama is not reachable at OLLAMA_BASE_URL.
        return {
            "status": "unavailable",
            "message": f"Could not reach Ollama at {url}: {error}",
        }

    except Exception as error:
        return {
            "status": "error",
            "message": f"Unexpected error while calling Ollama: {error}",
        }

    try:
        parsed = json.loads(raw_body)
    except json.JSONDecodeError as error:
        return {
            "status": "error",
            "message": f"Ollama returned a non-JSON response: {error}",
        }

    if "response" not in parsed:
        return {
            "status": "error",
            "message": f"Ollama response missing expected 'response' field: {parsed}",
        }

    return {
        "status": "ok",
        "text": parsed["response"],
    }


def embed(text: str) -> dict:
    """
    Call the local Ollama REST API (/api/embeddings) to convert
    `text` into a numeric vector representing its meaning.

    Returns one of:
      {"status": "ok", "embedding": [0.123, -0.045, ...]}
      {"status": "unavailable", "message": "..."}   -- Ollama unreachable
      {"status": "error", "message": "..."}          -- any other failure

    Never raises. Does not access the database, call any agent, or
    call the Orchestrator. Reads only OLLAMA_BASE_URL and
    OLLAMA_EMBED_MODEL from the environment -- nothing is hardcoded.
    """

    if not text or not text.strip():
        return {
            "status": "error",
            "message": "Cannot generate an embedding for empty text.",
        }

    url = f"{OLLAMA_BASE_URL.rstrip('/')}/api/embeddings"

    payload = {
        "model": OLLAMA_EMBED_MODEL,
        "prompt": text,
    }

    request_body = json.dumps(payload).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=request_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            raw_body = response.read().decode("utf-8")

    except urllib.error.URLError as error:
        return {
            "status": "unavailable",
            "message": f"Could not reach Ollama at {url}: {error}",
        }

    except Exception as error:
        return {
            "status": "error",
            "message": f"Unexpected error while calling Ollama: {error}",
        }

    try:
        parsed = json.loads(raw_body)
    except json.JSONDecodeError as error:
        return {
            "status": "error",
            "message": f"Ollama returned a non-JSON response: {error}",
        }

    if "embedding" not in parsed:
        return {
            "status": "error",
            "message": f"Ollama response missing expected 'embedding' field: {parsed}",
        }

    return {
        "status": "ok",
        "embedding": parsed["embedding"],
    }


def check_ollama_health(timeout_seconds: int = 3) -> dict:
    """
    Probe Ollama /api/tags quickly to report actual server and model availability.
    Never raises.
    """
    url = f"{OLLAMA_BASE_URL.rstrip('/')}/api/tags"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as error:
        return {
            "ollama_online": False,
            "llm_model": OLLAMA_MODEL,
            "llm_available": False,
            "embed_model": OLLAMA_EMBED_MODEL,
            "embed_available": False,
            "error": str(error),
        }
    except Exception as error:
        return {
            "ollama_online": False,
            "llm_model": OLLAMA_MODEL,
            "llm_available": False,
            "embed_model": OLLAMA_EMBED_MODEL,
            "embed_available": False,
            "error": str(error),
        }

    names = []
    for item in payload.get("models", []):
        name = item.get("name") or item.get("model") or ""
        if name:
            names.append(name)

    def _model_present(target: str) -> bool:
        t = (target or "").lower()
        return any(n.lower() == t or n.lower().startswith(t + ":") for n in names)

    return {
        "ollama_online": True,
        "installed_models": names,
        "llm_model": OLLAMA_MODEL,
        "llm_available": _model_present(OLLAMA_MODEL),
        "embed_model": OLLAMA_EMBED_MODEL,
        "embed_available": _model_present(OLLAMA_EMBED_MODEL),
        "error": None,
    }