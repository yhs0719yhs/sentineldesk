"""Currency helpers for SentinelDesk's cost reconciler."""

from __future__ import annotations


def usd_to_krw(usd: float, rate: float) -> int:
    """Convert USD to KRW using the configured reference rate."""
    return int(round(float(usd) * float(rate)))


def krw(value: int) -> str:
    """Format an integer KRW amount with thousands separators."""
    return f"₩{int(value):,}"


def usd(value: float) -> str:
    """Format a USD amount with two decimals."""
    return f"${float(value):,.2f}"
