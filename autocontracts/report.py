"""Build the fill report (JSON + Markdown): what was filled, what wasn't, problems."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .acroform import FillResult
from .models import ContractData

LOW_CONFIDENCE = 0.7

_DATE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_MONEY = re.compile(r"^\d+\.\d{2}$")
_DIGITS = re.compile(r"^\d+$")
_POSTCODE = re.compile(r"^\d{4}$")

_CHECKS = {
    "dob": (_DATE, "dd/mm/yyyy"),
    "disposal_date": (_DATE, "dd/mm/yyyy"),
    "licence_expiry": (_DATE, "dd/mm/yyyy"),
    "selling_price": (_MONEY, "money 0.00"),
    "dutiable_value": (_MONEY, "money 0.00"),
    "odometer": (_DIGITS, "digits only"),
}


def _validate(results: list[FillResult]) -> list[str]:
    out = []
    by = {r.key: r for r in results}
    for key, (rx, desc) in _CHECKS.items():
        r = by.get(key)
        if r and r.status == "filled" and r.value and not rx.match(r.value):
            out.append(f"{r.label}: value '{r.value}' does not look like {desc}")
    return out


def build_report(data: ContractData, results: list[FillResult],
                 contract_path: str, output_pdf: str) -> dict[str, Any]:
    filled = [r for r in results if r.status == "filled"]
    empty = [r for r in results if r.status == "empty"]
    missing = [r for r in results if r.status == "field_missing"]
    low = [r for r in filled if r.confidence < LOW_CONFIDENCE]
    warnings = _validate(results)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "contract": contract_path,
        "output_pdf": output_pdf,
        "extractor": data.extractor,
        "summary": {
            "fields_total": len(results),
            "filled": len(filled),
            "empty": len(empty),
            "field_missing": len(missing),
            "low_confidence": len(low),
            "validation_warnings": len(warnings),
        },
        "filled": [asdict(r) for r in filled],
        "empty": [asdict(r) for r in empty],
        "field_missing": [asdict(r) for r in missing],
        "low_confidence": [r.key for r in low],
        "validation_warnings": warnings,
    }


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    L = [
        "# MR9B fill report", "",
        f"- **Contract:** `{report['contract']}`",
        f"- **Output form:** `{report['output_pdf']}`",
        f"- **Extractor:** `{report['extractor']}`",
        f"- **Generated:** {report['generated_at']}", "",
        "## Summary", "",
        "| filled | empty | field missing | low confidence | warnings |",
        "|--:|--:|--:|--:|--:|",
        f"| {s['filled']} | {s['empty']} | {s['field_missing']} | "
        f"{s['low_confidence']} | {s['validation_warnings']} |", "",
        "## Filled fields", "",
        "| field | value | conf | MR9B field | note |",
        "|---|---|--:|---|---|",
    ]
    for r in report["filled"]:
        note = (r["note"] or "").replace("|", "\\|")
        L.append(f"| {r['label']} | {r['value']} | {r['confidence']:.2f} | "
                 f"{r['field_name']} | {note} |")
    if report["empty"]:
        L += ["", "## Not filled (no data found in contract)", ""]
        for r in report["empty"]:
            L.append(f"- {r['label']}" + (f" — {r['note']}" if r["note"] else ""))
    if report["field_missing"]:
        L += ["", "## Problems — could not place on form", ""]
        for r in report["field_missing"]:
            L.append(f"- {r['label']}: value `{r['value']}` — {r['note']}")
    if report["low_confidence"]:
        L += ["", "## Low-confidence values (verify before submitting)", ""]
        keys = set(report["low_confidence"])
        for r in report["filled"]:
            if r["key"] in keys:
                L.append(f"- {r['label']}: `{r['value']}` ({r['confidence']:.2f}) — {r['note']}")
    if report["validation_warnings"]:
        L += ["", "## Validation warnings", ""]
        L += [f"- {w}" for w in report["validation_warnings"]]
    L.append("")
    return "\n".join(L)


def write_reports(report: dict[str, Any], json_path: str | Path, md_path: str | Path) -> None:
    Path(json_path).parent.mkdir(parents=True, exist_ok=True)
    Path(json_path).write_text(json.dumps(report, indent=2))
    Path(md_path).write_text(render_markdown(report))
