"""SentinelDesk — a human-in-the-loop security desk for personal AI agents.

SentinelDesk intercepts payment, email, terminal and file-sharing requests before
an agent acts on them. It decomposes the request into a plan, runs specialised
subagents (risk auditor, cost reconciler, memory keeper), pauses WARN/BLOCK
actions at a human approval gate, and turns rejection reasons into long-lived
policies stored in ``memory/learned_policies.json``.

The package ships with a deterministic offline engine so the full pipeline can
be demonstrated without any API keys. When ``OPENAI_API_KEY`` /
``ANTHROPIC_API_KEY`` / ``LANGSMITH_API_KEY`` are configured, the Deep Agents
pipeline in :mod:`sentineldesk.live_pipeline` is selected instead while keeping
the exact same run / step / trace schema.
"""

from __future__ import annotations

__version__ = "0.1.0"
PROJECT_NAME = "SentinelDesk"

__all__ = ["__version__", "PROJECT_NAME"]
