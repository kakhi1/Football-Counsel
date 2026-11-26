"""
Football Counsel — Multi-Tier Gemini 3 / 3.1 / 2.5 Model Router
Routes tasks across specialized cloud Gemini models for optimal cost, speed, and reasoning depth:
  - TIER_LITE  (`gemini-3.1-flash-lite-preview`): Ultra-fast, low-cost worker sub-agents & intent routing
  - TIER_FLASH (`gemini-3-flash-preview`): Tactical analysis, context evaluation & SQL generation
  - TIER_PRO   (`gemini-3.1-pro-preview`): Lead Orchestrator synthesis & executive match dossiers

Client priority:
  1. Vertex AI (`GOOGLE_CLOUD_PROJECT` + `google-credentials.json`), matching `app.py`
     - `vertex:global` for Gemini 3 / 3.1 preview models
     - `vertex:<VERTEX_LOCATION>` (e.g. `us-central1`) for regional Gemini 2.5 models
  2. Gemini Developer API (`GOOGLE_API_KEY`) as automatic fallback

Automatically falls back across both clients and model tiers if an endpoint is invalid,
rate-limited, or unavailable. Permanently skips clients that return invalid-key/auth errors.
"""

import os
import time
from typing import Optional
from dotenv import load_dotenv
from agents.tracer import trace_step, trace_event, get_effective_level, TRACE_VERBOSE

load_dotenv()

TIER_LITE = "lite"
TIER_FLASH = "flash"
TIER_PRO = "pro"

# Model definitions with automatic fallback chains
MODEL_CHAINS = {
    TIER_LITE: [
        os.getenv("GEMINI_LITE_MODEL", "gemini-3.1-flash-lite-preview"),
        "gemini-3-flash-preview",
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
    ],
    TIER_FLASH: [
        os.getenv("GEMINI_FLASH_MODEL", "gemini-3-flash-preview"),
        "gemini-2.5-flash",
        "gemini-3.1-flash-lite-preview",
    ],
    TIER_PRO: [
        os.getenv("GEMINI_PRO_MODEL", "gemini-3.1-pro-preview"),
        os.getenv("GOOGLE_MODEL_NAME", "gemini-2.5-pro"),
        "gemini-3-flash-preview",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
    ],
}

_genai_clients: list[tuple[str, object]] = []
_client_initialized = False
_dead_clients: set[str] = set()


def _is_fatal_auth_error(err_str: str) -> bool:
    u = err_str.upper()
    return any(tok in u for tok in (
        "API_KEY_INVALID",
        "API KEY NOT VALID",
        "UNAUTHENTICATED",
        "INVALID_CREDENTIALS",
        "DEFAULTCREDENTIALSERROR",
    ))


def get_genai_clients() -> list[tuple[str, object]]:
    """
    Lazily initializes and caches available Google GenAI clients.
    Prefers Vertex AI (matching `app.py`) when service-account credentials exist,
    with API-key fallback if configured.
    """
    global _genai_clients, _client_initialized
    if _client_initialized:
        return _genai_clients

    _client_initialized = True

    project = os.getenv("GOOGLE_CLOUD_PROJECT")
    location = os.getenv("VERTEX_LOCATION", "us-central1")
    creds_file = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "google-credentials.json")
    creds_path = creds_file if os.path.isabs(creds_file) else os.path.join(
        os.path.dirname(os.path.dirname(__file__)), creds_file
    )

    if project and os.path.exists(creds_path):
        # Ensure google-auth can find the credentials file even when cwd differs
        if not os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = creds_path
        elif not os.path.exists(os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")) and os.path.exists(creds_path):
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = creds_path

        try:
            from google import genai
            # 1. Vertex AI global endpoint (hosts Gemini 3 / 3.1 previews & 2.5 models)
            _genai_clients.append(("vertex:global", genai.Client(vertexai=True, project=project, location="global")))
            trace_event("LLM", "Initialized Vertex AI client (global)", {"project": project}, min_level=TRACE_VERBOSE)
            # 2. Regional Vertex AI endpoint (e.g. us-central1, matching app.py)
            if location and location.lower() != "global":
                _genai_clients.append((f"vertex:{location}", genai.Client(vertexai=True, project=project, location=location)))
                trace_event("LLM", f"Initialized Vertex AI client ({location})", {"project": project}, min_level=TRACE_VERBOSE)
        except Exception as e:
            if get_effective_level() == 0:
                print(f"[ModelRouter] Vertex AI client init notice: {e}")
            trace_event("WARN", f"Vertex AI client init failed: {e}")

    api_key = os.getenv("GOOGLE_API_KEY")
    if api_key:
        try:
            from google import genai
            _genai_clients.append(("api_key", genai.Client(api_key=api_key)))
            trace_event("LLM", "Initialized Gemini API Key client (fallback)", min_level=TRACE_VERBOSE)
        except Exception as e:
            if get_effective_level() == 0:
                print(f"[ModelRouter] API Key client init notice: {e}")
            trace_event("WARN", f"API Key client init failed: {e}")

    if not _genai_clients:
        trace_event("FALLBACK", "No Google GenAI client configured (missing Vertex creds & GOOGLE_API_KEY)")

    return _genai_clients


def get_genai_client():
    """Returns the primary healthy Google GenAI client if available."""
    for name, client in get_genai_clients():
        if name not in _dead_clients:
            return client
    return None


def get_primary_model_name(tier: str = TIER_FLASH) -> str:
    """Returns the primary configured model ID for a given tier."""
    chain = MODEL_CHAINS.get(tier, MODEL_CHAINS[TIER_FLASH])
    return chain[0]


def _pick_clients_for_model(model_name: str, clients: list[tuple[str, object]]) -> list[tuple[str, object]]:
    """
    Orders available healthy clients best suited for `model_name`:
    - Preview Gemini 3/3.1 models try `vertex:global` before regional Vertex (where 3.x previews aren't deployed).
    - Stable Gemini 2.5 models try regional `vertex:<location>` first, then `vertex:global`, then `api_key`.
    """
    healthy = [(n, c) for n, c in clients if n not in _dead_clients]
    if "3" in model_name and "preview" in model_name:
        priority = lambda n: 0 if n == "vertex:global" else (1 if n.startswith("vertex:") else 2)
    else:
        priority = lambda n: 0 if (n.startswith("vertex:") and n != "vertex:global") else (1 if n == "vertex:global" else 2)
    return sorted(healthy, key=lambda item: priority(item[0]))


def generate_tiered_completion(
    prompt: str,
    system_instruction: Optional[str] = None,
    tier: str = TIER_FLASH,
    temperature: float = 0.3,
    max_output_tokens: int = 900,
) -> tuple[Optional[str], str]:
    """
    Calls Google Gemini using the requested model tier (`lite`, `flash`, or `pro`).
    Automatically tries healthy Vertex AI clients first, then API Key fallback.
    Returns `(response_text, model_used)` or `(None, 'deterministic-engine')` if offline/quota exceeded.
    """
    chain = MODEL_CHAINS.get(tier, MODEL_CHAINS[TIER_FLASH])
    seen = set()
    unique_chain = [m for m in chain if m and not (m in seen or seen.add(m))]

    with trace_step(
        "LLM",
        f"generate_tiered_completion(tier={tier})",
        inputs={
            "chain": unique_chain,
            "prompt_chars": len(prompt),
            "temp": temperature,
            "max_tokens": max_output_tokens,
        },
    ) as step:
        trace_event(
            "INFO",
            "LLM prompt payload",
            data={"system": system_instruction, "prompt": prompt},
            min_level=TRACE_VERBOSE,
        )

        clients = get_genai_clients()
        if not clients or all(n in _dead_clients for n, _ in clients):
            trace_event("FALLBACK", "No healthy GenAI client available → deterministic-engine")
            step.set_output(model_used="deterministic-engine", reason="no_healthy_client")
            return None, "deterministic-engine"

        try:
            from google.genai import types
        except ImportError:
            trace_event("FALLBACK", "google.genai.types import failed → deterministic-engine")
            step.set_output(model_used="deterministic-engine", reason="import_error")
            return None, "deterministic-engine"

        cfg_kwargs = {
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
        if system_instruction:
            cfg_kwargs["system_instruction"] = system_instruction
        config = types.GenerateContentConfig(**cfg_kwargs)

        attempt_num = 0
        for model_name in unique_chain:
            ordered_clients = _pick_clients_for_model(model_name, clients)
            for client_label, client in ordered_clients:
                if client_label in _dead_clients:
                    continue
                attempt_num += 1
                t_attempt = time.perf_counter()
                try:
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=config,
                    )
                    elapsed_ms = round((time.perf_counter() - t_attempt) * 1000.0, 1)
                    text = getattr(resp, "text", None) if resp else None
                    if text:
                        usage = getattr(resp, "usage_metadata", None)
                        usage_info = {}
                        if usage is not None:
                            in_tok = getattr(usage, "prompt_token_count", None)
                            out_tok = getattr(usage, "candidates_token_count", None)
                            if in_tok is not None:
                                usage_info["in_tokens"] = in_tok
                            if out_tok is not None:
                                usage_info["out_tokens"] = out_tok
                        clean_text = text.strip()
                        trace_event(
                            "LLM",
                            f"Model '{model_name}' via [{client_label}] succeeded (attempt {attempt_num})",
                            data={"latency_ms": elapsed_ms, "response_chars": len(clean_text), **usage_info},
                        )
                        trace_event(
                            "INFO",
                            "LLM response preview",
                            data={"response": clean_text},
                            min_level=TRACE_VERBOSE,
                        )
                        step.set_output(
                            model_used=model_name,
                            backend=client_label,
                            response_chars=len(clean_text),
                            **usage_info,
                        )
                        return clean_text, model_name
                    trace_event("WARN", f"Model '{model_name}' via [{client_label}] returned empty text ({elapsed_ms} ms)")
                except Exception as e:
                    elapsed_ms = round((time.perf_counter() - t_attempt) * 1000.0, 1)
                    err_msg = f"{type(e).__name__}: {e}"
                    if _is_fatal_auth_error(err_msg):
                        _dead_clients.add(client_label)
                        trace_event(
                            "FALLBACK",
                            f"Client [{client_label}] disabled (auth/key invalid, {elapsed_ms} ms) → switching client",
                            data={"error": err_msg},
                        )
                    else:
                        trace_event(
                            "FALLBACK",
                            f"Model '{model_name}' via [{client_label}] failed ({elapsed_ms} ms) → trying next",
                            data={"error": err_msg},
                        )
                    if get_effective_level() == 0:
                        print(f"[ModelRouter] Tier '{tier}' [{client_label}] '{model_name}' notice: {e}")
                    continue

        trace_event("FALLBACK", f"All models/clients in tier '{tier}' exhausted → deterministic-engine")
        step.set_output(model_used="deterministic-engine", reason="all_models_failed")
        return None, "deterministic-engine"
