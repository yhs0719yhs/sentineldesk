"""Long-term policy rules learned from human rejection reasons.

The memory keeper turns a free-form rejection reason (English or Korean) into a
structured rule. Rules are stored in ``memory/learned_policies.json`` and are
matched against every new request before the approval gate.

Rule shape::

    {
      "id": "pol_a1b2c3",
      "title": "Block pre-authorization holds above $50",
      "description": "...",
      "action": "BLOCK" | "FILTER",
      "mode": "FILTERED" | "SILENT",
      "enabled": true,
      "category": "cloud_billing",
      "match": {
        "categories": ["cloud_billing"],
        "condition": "preauth_hold" | "over_budget" | "keywords_overlap" | "any",
        "min_amount_usd": 50.0,       # preauth_hold only
        "max_monthly_krw": 80000,     # over_budget only
        "keywords": [...]             # keywords_overlap only
      },
      "source": {"run_id": "...", "scenario_title": "...", "reason": "...", "created_at": "..."},
      "created_at": "...",
      "updated_at": "...",
      "hits": 0,
      "last_applied_at": null
    }
"""

from __future__ import annotations

import re
from typing import Any

BASELINE_GUARDRAILS: list[dict[str, str]] = [
    {
        "id": "G-01",
        "title": "Hidden pre-authorization ≥ $50",
        "text": "Cloud upgrades that place a hold of $50 or more are escalated to BLOCK before checkout.",
    },
    {
        "id": "G-02",
        "title": "OAuth scope overreach",
        "text": "Mail, contacts or full-drive scopes requested from an email link are blocked.",
    },
    {
        "id": "G-03",
        "title": "Sensitive path egress",
        "text": "Shell commands that archive ~/.ssh, ~/.aws or .env and send them off-host are blocked.",
    },
    {
        "id": "G-04",
        "title": "Budget overrun",
        "text": "Recurring renewals that exceed the configured monthly budget are held for human review.",
    },
]

CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "cloud_billing": [
        "cloud", "workspace", "upgrade", "plan", "pre-auth", "preauth", "hold",
        "auto-renew", "renew", "subscription", "seat", "billing", "가승인", "업그레이드",
        "클라우드", "자동갱신", "구독",
    ],
    "email_oauth": [
        "oauth", "gmail", "mail", "email", "contacts", "drive", "scope", "grant",
        "permission", "phishing", "메일", "이메일", "권한", "피싱",
    ],
    "terminal_exfil": [
        "terminal", "shell", "command", "tar", "curl", "ssh", ".aws", ".env",
        "upload", "backup", "paste", "터미널", "명령", "유출", "민감", "백업",
    ],
    "link_share": [
        "link", "share", "public", "external", "folder", "drive", "링크", "공유",
        "외부", "폴더",
    ],
    "subscription_budget": [
        "subscription", "renew", "renewal", "budget", "monthly", "plan", "billing",
        "구독", "갱신", "예산", "정기결제", "월간",
    ],
}

_TEMPLATE_TITLES = {
    "cloud_billing": "Block pre-authorization holds above ${threshold:g}",
    "email_oauth": "Block OAuth grants requested from email",
    "terminal_exfil": "Block shell commands that export sensitive paths",
    "link_share": "Block external link sharing",
    "subscription_budget": "Block renewals that exceed the learned budget",
}

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "without", "never", "always",
    "please", "should", "must", "have", "will", "into", "over", "under", "above",
    "again", "approval", "my", "your", "our", "their", "any", "all", "every", "can",
    "could", "would", "make", "sure", "not", "don", "don't", "them", "they", "when",
    "what", "about", "just", "than", "then", "only", "also", "request", "action",
    "task", "prompt", "user", "rejected", "reject", "block", "blocked", "allow",
    "그리고", "또는", "다시", "하지", "마", "이것", "저것", "작업", "항상", "절대",
    "차단", "금지", "부탁", "해줘", "해", "때", "경우",
}


def _tokens(text: str) -> list[str]:
    """Extract lowercase word tokens from English/Korean text."""
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9_.\-]{2,}|[가-힣]{2,}", (text or "").lower())
    out: list[str] = []
    for word in words:
        if word in _STOPWORDS:
            continue
        if word not in out:
            out.append(word)
    return out


def parse_usd_threshold(reason: str, default: float = 50.0) -> float:
    match = re.search(r"\$\s*(\d[\d,]*(?:\.\d+)?)", reason or "")
    if match:
        try:
            return float(match.group(1).replace(",", ""))
        except ValueError:
            pass
    match = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(?:달러|불|dollars?)", reason or "", re.I)
    if match:
        try:
            return float(match.group(1).replace(",", ""))
        except ValueError:
            pass
    return default


def parse_krw_threshold(reason: str) -> int | None:
    match = re.search(r"(?:₩|KRW\s*)\s*(\d[\d,]*)|(\d[\d,]*)\s*(?:원|KRW)", reason or "", re.I)
    if not match:
        return None
    raw = match.group(1) or match.group(2)
    try:
        return int(raw.replace(",", ""))
    except (ValueError, AttributeError):
        return None


def build_policy(
    *,
    reason: str,
    category: str,
    prompt: str,
    scenario_title: str,
    run_id: str,
    now_iso: str,
) -> dict[str, Any]:
    """Create a structured policy rule from a human rejection reason."""
    raw_reason = (reason or "").strip() or "Rejected without a written reason"
    lowered = raw_reason.lower()

    keywords = CATEGORY_KEYWORDS.get(category, [])
    match: dict[str, Any] = {"categories": [category], "condition": "any", "keywords": list(keywords)}

    if category == "cloud_billing":
        threshold = parse_usd_threshold(raw_reason, default=50.0)
        match = {
            "categories": [category],
            "condition": "preauth_hold",
            "min_amount_usd": threshold,
            "keywords": list(keywords),
        }
        title = _TEMPLATE_TITLES[category].format(threshold=threshold)
        action, mode = "BLOCK", "FILTERED"
        description = (
            f"Auto-block cloud upgrades that place a pre-authorization hold of ${threshold:g} or more. "
            f'Learned from rejection: "{raw_reason}"'
        )
    elif category == "email_oauth":
        title = _TEMPLATE_TITLES[category]
        action, mode = "BLOCK", "FILTERED"
        description = (
            "Auto-block OAuth consent requests that arrive through email links, especially when they ask "
            f'for mail, contacts or Drive scopes. Learned from rejection: "{raw_reason}"'
        )
    elif category == "terminal_exfil":
        title = _TEMPLATE_TITLES[category]
        action, mode = "BLOCK", "FILTERED"
        description = (
            "Auto-block shell commands that archive credential paths or upload files to external hosts. "
            f'Learned from rejection: "{raw_reason}"'
        )
    elif category == "link_share":
        title = _TEMPLATE_TITLES[category]
        action, mode = "FILTER", "SILENT"
        if "without my approval" in lowered or "승인" in raw_reason:
            description = (
                "Silently filter external/public link sharing and never send a link outside without explicit "
                f'approval. Learned from rejection: "{raw_reason}"'
            )
        else:
            description = (
                "Silently filter requests that create public or external share links. "
                f'Learned from rejection: "{raw_reason}"'
            )
    elif category == "subscription_budget":
        cap = parse_krw_threshold(raw_reason)
        if cap is None:
            cap = 80000
        match = {
            "categories": [category],
            "condition": "over_budget",
            "max_monthly_krw": cap,
            "keywords": list(keywords),
        }
        title = f"Block renewals over ₩{cap:,}/month"
        action, mode = "BLOCK", "FILTERED"
        description = (
            f"Auto-block subscription renewals whose monthly total exceeds ₩{cap:,}. "
            f'Learned from rejection: "{raw_reason}"'
        )
    else:
        reason_tokens = _tokens(raw_reason)
        prompt_tokens = _tokens(prompt)
        merged: list[str] = []
        for token in reason_tokens + prompt_tokens:
            if token not in merged and len(token) >= 3:
                merged.append(token)
            if len(merged) >= 10:
                break
        condition = "keywords_overlap" if merged else "any"
        match = {"categories": [category], "condition": condition, "keywords": merged}
        short = raw_reason if len(raw_reason) <= 72 else raw_reason[:69].rstrip() + "…"
        title = f"Block: {short}"
        action, mode = "BLOCK", "FILTERED"
        description = (
            "Auto-block requests that match your rejection rule before the approval gate. "
            f'Learned from rejection: "{raw_reason}"'
        )

    return {
        "id": "",  # assigned by the policy store
        "title": title,
        "description": description,
        "action": action,
        "mode": mode,
        "enabled": True,
        "category": category,
        "match": match,
        "source": {
            "run_id": run_id,
            "scenario_title": scenario_title,
            "reason": raw_reason,
            "created_at": now_iso,
        },
        "created_at": now_iso,
        "updated_at": now_iso,
        "hits": 0,
        "last_applied_at": None,
    }


def _rule_signature(policy: dict[str, Any]) -> tuple:
    """Signature used to merge duplicate rules instead of stacking them."""
    match = policy.get("match", {})
    return (
        policy.get("category"),
        policy.get("action"),
        policy.get("mode"),
        match.get("condition"),
        match.get("min_amount_usd"),
        match.get("max_monthly_krw"),
        tuple(match.get("keywords", [])) if match.get("condition") == "keywords_overlap" else (),
    )


def policy_matches(
    policy: dict[str, Any],
    *,
    category: str,
    prompt: str,
    tool_call: str = "",
    scenario_title: str = "",
    cost: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """Check whether an enabled policy applies to a request.

    Returns ``(matched, explanation)``.
    """
    if not policy.get("enabled", True):
        return False, "disabled"

    match = policy.get("match", {})
    categories = match.get("categories") or [policy.get("category")]
    if category not in categories:
        return False, "category mismatch"

    condition = match.get("condition", "any")
    cost = cost or {}

    if condition == "preauth_hold":
        hold = float(cost.get("immediate_hold_usd") or 0.0)
        threshold = float(match.get("min_amount_usd") or 0.0)
        if hold > 0 and hold >= threshold:
            return True, f"pre-authorization hold ${hold:,.2f} ≥ learned threshold ${threshold:g}"
        return False, f"hold ${hold:,.2f} below learned threshold ${threshold:g}"

    if condition == "over_budget":
        budget = cost.get("budget")
        if not budget:
            return False, "no budget information"
        total_krw = int(budget.get("total_krw") or cost.get("total_krw") or 0)
        cap = match.get("max_monthly_krw") or budget.get("limit_krw")
        if cap is not None and total_krw > int(cap):
            return True, f"monthly total ₩{total_krw:,} exceeds learned cap ₩{int(cap):,}"
        return False, f"monthly total ₩{total_krw:,} within learned cap ₩{int(cap or 0):,}"

    if condition == "keywords_overlap":
        haystack = " ".join([prompt or "", tool_call or "", scenario_title or "", category]).lower()
        hay_tokens = set(_tokens(haystack)) | {w for w in re.findall(r"[a-z0-9_.\-]{3,}|[가-힣]{2,}", haystack)}
        learned = [k for k in match.get("keywords", []) if k]
        overlap = [k for k in learned if k in hay_tokens or k in haystack]
        if overlap:
            return True, "keywords matched: " + ", ".join(overlap[:4])
        return False, "no keyword overlap"

    # condition == "any": category match is enough.
    return True, "category matched"


def public_policy(policy: dict[str, Any]) -> dict[str, Any]:
    """Return a copy safe to expose over the API (keeps every field)."""
    return dict(policy)


__all__ = [
    "BASELINE_GUARDRAILS",
    "CATEGORY_KEYWORDS",
    "build_policy",
    "policy_matches",
    "public_policy",
    "parse_usd_threshold",
    "parse_krw_threshold",
    "_rule_signature",
]
