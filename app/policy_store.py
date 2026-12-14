"""Policy access with runtime overrides.

`config/policy.yaml` is the reviewed default. The admin UI writes `policy_overrides`
rows (dot-paths) which are deep-merged on read, so an evaluator can change discount
authority or follow-up cadence live and the very next agent turn obeys it.
"""

from __future__ import annotations

import copy
from functools import lru_cache
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, PolicyOverride
from app.settings import CONFIG_DIR, load_config


@lru_cache(maxsize=1)
def _base_policy(_mtime: float = 0.0) -> dict[str, Any]:
    return copy.deepcopy(load_config("policy"))


def base_policy() -> dict[str, Any]:
    return copy.deepcopy(_base_policy((CONFIG_DIR / "policy.yaml").stat().st_mtime))


def _set_path(tree: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    node = tree
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def _get_path(tree: dict[str, Any], path: str) -> Any:
    node: Any = tree
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(path)
        node = node[part]
    return node


def get_policy(db: Session | None = None) -> dict[str, Any]:
    policy = base_policy()
    if db is None:
        return policy
    for override in db.execute(select(PolicyOverride)).scalars():
        try:
            _get_path(policy, override.path)  # only overwrite existing leaves
        except KeyError:
            continue
        _set_path(policy, override.path, override.value_json)
    return policy


def flattened_paths(tree: dict[str, Any], prefix: str = "") -> list[str]:
    """All leaf paths, used to render an editable form in the admin UI."""
    out: list[str] = []
    for key, value in tree.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            out.extend(flattened_paths(value, f"{path}."))
        else:
            out.append(path)
    return out


def set_override(db: Session, path: str, value: Any, actor: str = "admin") -> PolicyOverride:
    """Validate against the YAML shape, persist, and audit the change."""
    base = base_policy()
    try:
        current = _get_path(base, path)
    except KeyError as exc:
        raise ValueError(f"Unknown policy path: {path}") from exc
    coerced = _coerce(current, value)
    row = db.execute(select(PolicyOverride).where(PolicyOverride.path == path)).scalar_one_or_none()
    before = row.value_json if row else current
    if row is None:
        row = PolicyOverride(path=path, value_json=coerced, updated_by=actor)
        db.add(row)
    else:
        row.value_json = coerced
        row.updated_by = actor
    db.add(
        AuditLog(
            actor=actor,
            action="policy_override_set",
            entity="policy",
            entity_id=path,
            diff_json={"before": before, "after": coerced},
        )
    )
    db.commit()
    db.refresh(row)
    return row


def clear_override(db: Session, path: str, actor: str = "admin") -> bool:
    row = db.execute(select(PolicyOverride).where(PolicyOverride.path == path)).scalar_one_or_none()
    if row is None:
        return False
    db.delete(row)
    db.add(
        AuditLog(
            actor=actor,
            action="policy_override_cleared",
            entity="policy",
            entity_id=path,
            diff_json={"removed": row.value_json},
        )
    )
    db.commit()
    return True


def _coerce(current: Any, value: Any) -> Any:
    """Keep types stable — a form field arrives as a string but the policy is typed."""
    if isinstance(current, bool):
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    if isinstance(current, int) and not isinstance(current, bool):
        return int(value)
    if isinstance(current, float):
        return float(value)
    if isinstance(current, list) and isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return value
