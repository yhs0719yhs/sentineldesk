"""Persistent long-term policy memory (``memory/learned_policies.json``)."""

from __future__ import annotations

import copy
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .policies import _rule_signature, policy_matches


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class PolicyStore:
    """Thread-safe JSON store for learned policies."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({"version": 1, "updated_at": utc_now_iso(), "rules": []})
        self._data = self._read()

    # ---------------------------------------------------------------- io
    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {"version": 1, "updated_at": utc_now_iso(), "rules": []}
        if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
            data = {"version": 1, "updated_at": utc_now_iso(), "rules": []}
        data.setdefault("version", 1)
        data.setdefault("updated_at", utc_now_iso())
        return data

    def _write(self, data: dict[str, Any]) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def _save(self) -> None:
        self._data["updated_at"] = utc_now_iso()
        self._write(self._data)

    # ---------------------------------------------------------------- read
    @property
    def rules(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._data["rules"])

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def get(self, policy_id: str) -> dict[str, Any] | None:
        with self._lock:
            for rule in self._data["rules"]:
                if rule.get("id") == policy_id:
                    return copy.deepcopy(rule)
        return None

    # ---------------------------------------------------------------- write
    def upsert(self, policy: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Insert a new rule or merge into an existing equivalent rule.

        Returns ``(rule, created)``.
        """
        with self._lock:
            sig = _rule_signature(policy)
            for existing in self._data["rules"]:
                if _rule_signature(existing) == sig:
                    existing["title"] = policy["title"]
                    existing["description"] = policy["description"]
                    existing["action"] = policy["action"]
                    existing["mode"] = policy["mode"]
                    existing["enabled"] = True
                    existing["match"] = copy.deepcopy(policy["match"])
                    existing["source"] = copy.deepcopy(policy["source"])
                    existing["updated_at"] = policy.get("updated_at") or utc_now_iso()
                    self._save()
                    return copy.deepcopy(existing), False

            existing_ids = {r.get("id") for r in self._data["rules"]}
            new_id = "pol_" + uuid.uuid4().hex[:6]
            while new_id in existing_ids:
                new_id = "pol_" + uuid.uuid4().hex[:6]
            record = copy.deepcopy(policy)
            record["id"] = new_id
            record["enabled"] = True
            record.setdefault("hits", 0)
            record.setdefault("last_applied_at", None)
            self._data["rules"].append(record)
            self._save()
            return copy.deepcopy(record), True

    def toggle(self, policy_id: str, enabled: bool) -> dict[str, Any] | None:
        with self._lock:
            for rule in self._data["rules"]:
                if rule.get("id") == policy_id:
                    rule["enabled"] = bool(enabled)
                    rule["updated_at"] = utc_now_iso()
                    self._save()
                    return copy.deepcopy(rule)
        return None

    def remove(self, policy_id: str) -> bool:
        with self._lock:
            before = len(self._data["rules"])
            self._data["rules"] = [r for r in self._data["rules"] if r.get("id") != policy_id]
            removed = len(self._data["rules"]) != before
            if removed:
                self._save()
            return removed

    def reset(self) -> int:
        with self._lock:
            count = len(self._data["rules"])
            self._data["rules"] = []
            self._save()
            return count

    def apply_hit(self, policy_id: str, now_iso: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            for rule in self._data["rules"]:
                if rule.get("id") == policy_id:
                    rule["hits"] = int(rule.get("hits", 0)) + 1
                    rule["last_applied_at"] = now_iso or utc_now_iso()
                    self._data["updated_at"] = rule["last_applied_at"]
                    self._save()
                    return copy.deepcopy(rule)
        return None

    def match(
        self,
        *,
        category: str,
        prompt: str,
        tool_call: str = "",
        scenario_title: str = "",
        cost: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Return every enabled policy that applies, with its explanation."""
        matched: list[dict[str, Any]] = []
        for rule in self.rules:
            ok, why = policy_matches(
                rule,
                category=category,
                prompt=prompt,
                tool_call=tool_call,
                scenario_title=scenario_title,
                cost=cost,
            )
            if ok:
                matched.append({"policy": rule, "explanation": why})
        return matched
