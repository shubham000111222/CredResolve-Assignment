"""Export the OpenAPI schema and a human-readable endpoint table.

    python -m scripts.export_openapi

Writes `docs/openapi.json` (the contract, committed so reviewers can diff it) and
`docs/api.md` (the same thing as a table, grouped by tag).
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

DOCS = Path("docs")


def main() -> int:
    from app.main import app

    schema = app.openapi()
    DOCS.mkdir(exist_ok=True)
    (DOCS / "openapi.json").write_text(json.dumps(schema, indent=2, sort_keys=True))

    grouped: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for path, methods in schema["paths"].items():
        for method, spec in methods.items():
            tag = (spec.get("tags") or ["untagged"])[0]
            summary = spec.get("summary") or spec.get("operationId") or ""
            grouped[tag].append((method.upper(), path, summary))

    lines = [
        "# HTTP API",
        "",
        f"_Generated from the running app by `python -m scripts.export_openapi`. "
        f"{len(schema['paths'])} paths, {len(schema.get('components', {}).get('schemas', {}))} schemas._",
        "",
        "The chat UI and the dashboard are clients of these routes; there is no hidden API.",
        "Admin routes require `X-Admin-Token`.",
        "",
    ]
    for tag in sorted(grouped):
        lines.append(f"## {tag}")
        lines.append("")
        lines.append("| Method | Path | Purpose |")
        lines.append("|---|---|---|")
        for method, path, summary in sorted(grouped[tag], key=lambda row: row[1]):
            lines.append(f"| {method} | `{path}` | {summary} |")
        lines.append("")

    lines += [
        "## Interactive docs",
        "",
        "Run the app and open `/docs` (Swagger UI) or `/redoc`.",
        "",
        "## Error shape",
        "",
        "Validation failures return FastAPI's `422` with a `detail` list. Domain errors return",
        '`4xx` with `{"detail": "..."}`. Model failures are never surfaced as HTTP errors:',
        "the agent answers with a safe fallback, escalates, and records the trace.",
        "",
    ]
    (DOCS / "api.md").write_text("\n".join(lines))

    print(f"wrote docs/openapi.json ({len(schema['paths'])} paths) and docs/api.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
