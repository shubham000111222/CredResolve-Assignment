"""Formatting helpers shared by prompts, replies and reports.

Indian digit grouping (₹1,40,000) is what a customer reads as a price; the report uses the
same helper so a number never looks different in two places.
"""

from __future__ import annotations


def _group_indian(digits: str) -> str:
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def inr(value: float | int | None, *, decimals: int = 0) -> str:
    if value is None:
        return "—"
    amount = f"{abs(float(value)):,.{decimals}f}"
    whole, _, fraction = amount.partition(".")
    grouped = _group_indian(whole.replace(",", ""))
    sign = "-" if float(value) < 0 else ""
    return f"₹{sign}{grouped}{'.' + fraction if fraction else ''}"
