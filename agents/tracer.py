"""
Football Counsel — Structured Step-by-Step Agent Tracer & Observability Engine

Controlled via environment variables or programmatic API:
  - AGENT_TRACE=0 | off       (default: silent, zero noise in production)
  - AGENT_TRACE=1 | summary   (clean colored live step tree with timings, routes, models, key numbers)
  - AGENT_TRACE=2 | verbose   (full step tree + intermediate math, SQL queries, LLM prompts & responses)
  - AGENT_TRACE_FILE=1        (also append structured JSONL trace records to logs/agent_traces.jsonl)

Can also be enabled per-request (e.g. GET /api/matches/<id>?trace=1 or POST /api/chat {"trace": true})
using `trace_session(...)` so traces are captured cleanly in memory and returned in API responses
without polluting other requests.
"""

import contextvars
import json
import os
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Optional

# Trace verbosity levels
TRACE_OFF = 0
TRACE_SUMMARY = 1
TRACE_VERBOSE = 2

_LEVEL_MAP = {
    "0": TRACE_OFF,
    "off": TRACE_OFF,
    "false": TRACE_OFF,
    "no": TRACE_OFF,
    "1": TRACE_SUMMARY,
    "on": TRACE_SUMMARY,
    "true": TRACE_SUMMARY,
    "summary": TRACE_SUMMARY,
    "info": TRACE_SUMMARY,
    "2": TRACE_VERBOSE,
    "verbose": TRACE_VERBOSE,
    "debug": TRACE_VERBOSE,
    "full": TRACE_VERBOSE,
}

# ANSI color codes (auto-disabled if NO_COLOR is set or non-TTY unless forced)
_USE_COLOR = (
    os.getenv("NO_COLOR") is None
    and (
        os.getenv("FORCE_COLOR") == "1"
        or (hasattr(sys.stdout, "isatty") and sys.stdout.isatty())
        or os.name == "nt"
    )
)

_C = {
    "reset": "\033[0m" if _USE_COLOR else "",
    "dim": "\033[2m" if _USE_COLOR else "",
    "bold": "\033[1m" if _USE_COLOR else "",
    "cyan": "\033[36m" if _USE_COLOR else "",
    "green": "\033[32m" if _USE_COLOR else "",
    "yellow": "\033[33m" if _USE_COLOR else "",
    "red": "\033[31m" if _USE_COLOR else "",
    "magenta": "\033[35m" if _USE_COLOR else "",
    "blue": "\033[34m" if _USE_COLOR else "",
    "white": "\033[97m" if _USE_COLOR else "",
}

_KIND_COLOR = {
    "GRAPH": "magenta",
    "ORCH": "cyan",
    "AGENT": "green",
    "MATH": "blue",
    "ROUTE": "yellow",
    "SQL": "magenta",
    "LLM": "yellow",
    "DB": "blue",
    "FALLBACK": "red",
    "WARN": "red",
    "ERROR": "red",
    "INFO": "dim",
}

_global_level_override: Optional[int] = None
_active_session_var: contextvars.ContextVar[Optional["TraceSession"]] = contextvars.ContextVar(
    "football_counsel_trace_session", default=None
)
_depth_var: contextvars.ContextVar[int] = contextvars.ContextVar(
    "football_counsel_trace_depth", default=0
)


def parse_trace_level(value: Any) -> int:
    if isinstance(value, bool):
        return TRACE_SUMMARY if value else TRACE_OFF
    if isinstance(value, int):
        return max(TRACE_OFF, min(TRACE_VERBOSE, value))
    if value is None:
        return TRACE_OFF
    return _LEVEL_MAP.get(str(value).strip().lower(), TRACE_OFF)


def get_env_trace_level() -> int:
    if _global_level_override is not None:
        return _global_level_override
    return parse_trace_level(os.getenv("AGENT_TRACE", "0"))


def set_trace_level(level: Any) -> int:
    """Programmatically sets the process-wide default trace level (0, 1, or 2)."""
    global _global_level_override
    parsed = parse_trace_level(level)
    _global_level_override = parsed
    return parsed


def _should_write_file() -> bool:
    return os.getenv("AGENT_TRACE_FILE", "0").strip().lower() in ("1", "true", "yes", "on")


def _safe_preview(val: Any, max_len: int = 240) -> Any:
    """Truncates long strings/lists safely for readable terminal output."""
    if isinstance(val, str):
        compact = " ".join(val.split())
        if len(compact) > max_len:
            return compact[: max_len - 3] + "..."
        return compact
    if isinstance(val, float):
        return round(val, 4)
    if isinstance(val, dict):
        return {k: _safe_preview(v, max_len=max_len) for k, v in list(val.items())[:12]}
    if isinstance(val, list):
        if len(val) > 6:
            return [_safe_preview(x, max_len=max_len) for x in val[:5]] + [f"... (+{len(val) - 5} more)"]
        return [_safe_preview(x, max_len=max_len) for x in val]
    return val


def _format_kv(data: Optional[dict], verbose: bool = False) -> str:
    if not data:
        return ""
    limit = 420 if verbose else 120
    parts = []
    for k, v in data.items():
        if v is None:
            continue
        pv = _safe_preview(v, max_len=limit)
        if isinstance(pv, (dict, list)):
            try:
                pv_str = json.dumps(pv, ensure_ascii=False)
            except Exception:
                pv_str = str(pv)
        else:
            pv_str = str(pv)
        parts.append(f"{k}={pv_str}")
    return " | ".join(parts)


def _safe_print(line: str):
    """Prints safely on Windows consoles even when Unicode symbols are present."""
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        encoded = line.encode(sys.stdout.encoding or "utf-8", errors="replace").decode(
            sys.stdout.encoding or "utf-8", errors="replace"
        )
        print(encoded, flush=True)


class TraceSession:
    """Collects all structured trace spans and events for one logical execution."""

    def __init__(
        self,
        name: str,
        level: int = TRACE_SUMMARY,
        print_live: bool = True,
        write_file: Optional[bool] = None,
        log_path: Optional[str] = None,
        metadata: Optional[dict] = None,
    ):
        self.trace_id = uuid.uuid4().hex[:10]
        self.name = name
        self.level = level
        self.print_live = print_live and level > TRACE_OFF
        self.write_file = _should_write_file() if write_file is None else write_file
        self.log_path = log_path or os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "logs", "agent_traces.jsonl"
        )
        self.metadata = metadata or {}
        self.started_at = datetime.now(timezone.utc).isoformat()
        self._t0 = time.perf_counter()
        self.events: list[dict] = []
        self._step_counter = 0

    def next_seq(self) -> int:
        self._step_counter += 1
        return self._step_counter

    @property
    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self._t0) * 1000.0, 2)

    def record(self, entry: dict):
        self.events.append(entry)

    def to_dict(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "name": self.name,
            "level": self.level,
            "started_at": self.started_at,
            "total_ms": self.elapsed_ms,
            "metadata": self.metadata,
            "event_count": len(self.events),
            "events": self.events,
        }

    def flush_to_file(self):
        if not self.write_file:
            return
        try:
            os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(self.to_dict(), ensure_ascii=False, default=str) + "\n")
        except Exception as e:
            _safe_print(f"[Tracer] Could not write trace file: {e}")


def get_active_session() -> Optional[TraceSession]:
    return _active_session_var.get()


def get_effective_level() -> int:
    session = _active_session_var.get()
    if session is not None:
        return session.level
    return get_env_trace_level()


def _render_prefix(depth: int, kind: str) -> str:
    indent = "  " * depth
    branch = "├─ " if depth > 0 else "▶ "
    color_name = _KIND_COLOR.get(kind.upper(), "white")
    col = _C.get(color_name, "")
    return f"{_C['dim']}{indent}{branch}{_C['reset']}{col}[{kind.upper()}]{_C['reset']}"


@contextmanager
def trace_session(
    name: str,
    level: Optional[Any] = None,
    print_live: bool = True,
    write_file: Optional[bool] = None,
    log_path: Optional[str] = None,
    metadata: Optional[dict] = None,
):
    """
    Context manager that starts a fresh TraceSession for a request, CLI run, or test case.
    Returns the `TraceSession` instance so callers can inspect `session.events` or `session.to_dict()`.
    """
    eff_level = parse_trace_level(level) if level is not None else get_env_trace_level()
    session = TraceSession(
        name=name,
        level=eff_level,
        print_live=print_live,
        write_file=write_file,
        log_path=log_path,
        metadata=metadata,
    )
    tok_session = _active_session_var.set(session)
    tok_depth = _depth_var.set(0)

    if session.print_live:
        meta_str = _format_kv(metadata, verbose=(eff_level >= TRACE_VERBOSE))
        suffix = f" ({meta_str})" if meta_str else ""
        _safe_print(
            f"\n{_C['bold']}{_C['cyan']}══ TRACE [{session.trace_id}] {name}{suffix} ══{_C['reset']}"
        )

    try:
        yield session
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}"
        session.record({
            "seq": session.next_seq(),
            "depth": 0,
            "type": "event",
            "kind": "ERROR",
            "message": err_msg,
            "data": {},
        })
        if session.print_live:
            _safe_print(f"{_render_prefix(0, 'ERROR')} {_C['red']}{err_msg}{_C['reset']}")
        raise
    finally:
        if session.print_live:
            _safe_print(
                f"{_C['bold']}{_C['cyan']}══ END TRACE [{session.trace_id}] {name} "
                f"• {session.elapsed_ms:.1f} ms • {len(session.events)} events ══{_C['reset']}"
            )
        session.flush_to_file()
        _active_session_var.reset(tok_session)
        _depth_var.reset(tok_depth)


class StepHandle:
    """Mutable handle yielded by `trace_step` so the block can attach outputs or extra metrics."""

    def __init__(self, entry: dict, session: Optional[TraceSession], depth: int, level: int):
        self._entry = entry
        self._session = session
        self._depth = depth
        self._level = level
        self.outputs: dict[str, Any] = {}

    def set_output(self, **kwargs):
        self.outputs.update(kwargs)

    def detail(self, message: str, data: Optional[dict] = None, min_level: int = TRACE_VERBOSE):
        trace_event("INFO", message, data=data, min_level=min_level)


@contextmanager
def trace_step(
    kind: str,
    name: str,
    inputs: Optional[dict] = None,
    min_level: int = TRACE_SUMMARY,
):
    """
    Wraps a logical pipeline step (Orchestrator stage, Sub-Agent, Math model, SQL query, LLM call).
    Logs entry, elapsed time in ms, outputs, and any exception.
    """
    eff_level = get_effective_level()
    session = _active_session_var.get()

    if eff_level < min_level:
        yield StepHandle({}, session, 0, eff_level)
        return

    depth = _depth_var.get()
    seq = session.next_seq() if session else 0
    t0 = time.perf_counter()

    should_print = (session.print_live if session is not None else eff_level >= min_level)
    verbose = eff_level >= TRACE_VERBOSE

    if should_print:
        in_str = _format_kv(inputs, verbose=verbose)
        in_part = f" {_C['dim']}({in_str}){_C['reset']}" if in_str else ""
        _safe_print(f"{_render_prefix(depth, kind)} {_C['bold']}{name}{_C['reset']}{in_part}")

    entry = {
        "seq": seq,
        "depth": depth,
        "type": "step",
        "kind": kind.upper(),
        "name": name,
        "inputs": _safe_preview(inputs, max_len=500 if verbose else 160) if inputs else {},
        "outputs": {},
        "status": "ok",
        "duration_ms": 0.0,
    }
    handle = StepHandle(entry, session, depth, eff_level)
    tok_depth = _depth_var.set(depth + 1)

    try:
        yield handle
    except Exception as exc:
        entry["status"] = "error"
        entry["error"] = f"{type(exc).__name__}: {exc}"
        entry["duration_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        if session is not None:
            session.record(entry)
        if should_print:
            indent = "  " * (depth + 1)
            _safe_print(
                f"{_C['dim']}{indent}✖ {_C['reset']}{_C['red']}ERROR ({entry['duration_ms']:.1f} ms): "
                f"{entry['error']}{_C['reset']}"
            )
        raise
    else:
        entry["duration_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        if handle.outputs:
            entry["outputs"] = _safe_preview(handle.outputs, max_len=600 if verbose else 180)
        if session is not None:
            session.record(entry)
        if should_print:
            indent = "  " * (depth + 1)
            out_str = _format_kv(handle.outputs, verbose=verbose)
            out_part = f" → {out_str}" if out_str else ""
            _safe_print(
                f"{_C['dim']}{indent}└─ done in {entry['duration_ms']:.1f} ms{out_part}{_C['reset']}"
            )
    finally:
        _depth_var.reset(tok_depth)


def trace_event(
    kind: str,
    message: str,
    data: Optional[dict] = None,
    min_level: int = TRACE_SUMMARY,
):
    """Logs a single atomic step event (e.g., matched chat route, fallback triggered, SQL row count)."""
    eff_level = get_effective_level()
    if eff_level < min_level:
        return

    session = _active_session_var.get()
    depth = _depth_var.get()
    verbose = eff_level >= TRACE_VERBOSE
    should_print = (session.print_live if session is not None else True)

    entry = {
        "seq": session.next_seq() if session else 0,
        "depth": depth,
        "type": "event",
        "kind": kind.upper(),
        "message": message,
        "data": _safe_preview(data, max_len=600 if verbose else 180) if data else {},
    }
    if session is not None:
        session.record(entry)

    if should_print:
        data_str = _format_kv(data, verbose=verbose)
        suffix = f" {_C['dim']}| {data_str}{_C['reset']}" if data_str else ""
        _safe_print(f"{_render_prefix(depth, kind)} {message}{suffix}")
