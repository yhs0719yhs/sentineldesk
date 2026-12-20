"""Runtime configuration for SentinelDesk."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent
STATIC_DIR = PACKAGE_DIR / "static"

DEFAULT_HOST = os.environ.get("SENTINEL_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.environ.get("SENTINEL_PORT", "4320"))
DEFAULT_USD_KRW = float(os.environ.get("SENTINEL_USD_KRW", "1450"))
DEFAULT_MODEL_OFFLINE = "sentinel-deterministic-v1"

# Latency animation pace used by the browser (milliseconds per revealed step).
DEFAULT_STEP_DELAY_MS = int(os.environ.get("SENTINEL_STEP_DELAY_MS", "420"))


def default_memory_path() -> Path:
    override = os.environ.get("SENTINEL_MEMORY_PATH")
    if override:
        return Path(override)
    return PROJECT_ROOT / "memory" / "learned_policies.json"


def default_traces_dir() -> Path:
    override = os.environ.get("SENTINEL_TRACES_DIR")
    if override:
        return Path(override)
    return PROJECT_ROOT / "traces"


@dataclass(frozen=True)
class KeysStatus:
    openai: bool
    anthropic: bool
    langsmith: bool

    @property
    def any_llm(self) -> bool:
        return self.openai or self.anthropic

    def public(self) -> dict:
        return {
            "openai": self.openai,
            "anthropic": self.anthropic,
            "langsmith": self.langsmith,
            "any_llm": self.any_llm,
        }


def keys_status(environ: dict | None = None) -> KeysStatus:
    env = os.environ if environ is None else environ
    return KeysStatus(
        openai=bool(env.get("OPENAI_API_KEY", "").strip()),
        anthropic=bool(env.get("ANTHROPIC_API_KEY", "").strip()),
        langsmith=bool(env.get("LANGSMITH_API_KEY", "").strip()),
    )


def requested_engine(environ: dict | None = None) -> str:
    """Return the engine preference: ``auto`` (default), ``live`` or ``offline``."""
    env = os.environ if environ is None else environ
    value = env.get("SENTINEL_ENGINE", "auto").strip().lower()
    if value not in {"auto", "live", "offline"}:
        return "auto"
    return value


def live_model_name(environ: dict | None = None) -> str:
    env = os.environ if environ is None else environ
    explicit = env.get("SENTINEL_MODEL", "").strip()
    if explicit:
        return explicit
    if keys_status(env).openai:
        return "openai:gpt-4o-mini"
    return "anthropic:claude-sonnet-4-5"


def select_engine_mode(environ: dict | None = None) -> str:
    """Decide which engine mode should run.

    Returns one of:
      - ``langchain-live``: real Deep Agents + LangChain pipeline
      - ``offline-deterministic``: deterministic offline engine
    """
    env = os.environ if environ is None else environ
    preference = requested_engine(env)
    status = keys_status(env)
    if preference == "offline":
        return "offline-deterministic"
    if preference == "live":
        return "langchain-live"
    return "langchain-live" if status.any_llm else "offline-deterministic"


def langsmith_enabled(environ: dict | None = None) -> bool:
    env = os.environ if environ is None else environ
    if not keys_status(env).langsmith:
        return False
    flag = env.get("LANGSMITH_TRACING", "true").strip().lower()
    return flag not in {"0", "false", "no", "off"}
