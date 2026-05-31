"""End-to-end orchestration: contract in -> filled MR9B + report out."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .acroform import fill_form, FillResult
from .extract import make_extractor, load_json
from .models import ContractData
from .report import build_report, write_reports

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATE = ROOT / "forms" / "mr9b.pdf"


@dataclass
class PipelineOutputs:
    data: ContractData
    results: list[FillResult]
    report: dict
    output_pdf: Path
    report_json: Path
    report_md: Path


def run(contract: Optional[str] = None, from_json: Optional[str] = None,
        template: str | Path = DEFAULT_TEMPLATE, outdir: str | Path = "output",
        model: Optional[str] = None, provider: Optional[str] = None) -> PipelineOutputs:
    """Run the full pipeline. Provide exactly one of ``contract`` or ``from_json``.

    ``provider`` selects the extraction backend (``anthropic`` / ``openai`` /
    ``openrouter``); when omitted it is auto-detected from the API key present in
    the environment.
    """
    if bool(contract) == bool(from_json):
        raise ValueError("Provide exactly one of contract=... or from_json=...")

    if from_json:
        data = load_json(from_json)
        source = from_json
    else:
        # The XOR check above guarantees contract is set here; assert for clarity
        # and to satisfy type checkers.
        assert contract is not None
        data = make_extractor(provider=provider, model=model).extract(contract)
        source = contract

    outdir = Path(outdir)
    stem = Path(source).stem.replace(" ", "_")
    output_pdf = outdir / f"{stem}.mr9b.filled.pdf"
    report_json = outdir / f"{stem}.report.json"
    report_md = outdir / f"{stem}.report.md"

    results = fill_form(data, template, output_pdf)
    report = build_report(data, results, str(source), str(output_pdf))
    write_reports(report, report_json, report_md)
    return PipelineOutputs(data, results, report, output_pdf, report_json, report_md)
