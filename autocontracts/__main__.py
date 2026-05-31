"""CLI: ``python -m autocontracts``.

    # Real run: extract from the contract image with Claude vision, then fill.
    export ANTHROPIC_API_KEY=sk-...
    python -m autocontracts --contract "Instagram Message Image.jpg"

    # Offline run: fill from a pre-extracted JSON fixture (no API key).
    python -m autocontracts --from-json samples/contract_alfa.json
"""

from __future__ import annotations

import argparse
import sys

from .pipeline import run, DEFAULT_TEMPLATE


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="autocontracts",
        description="Fill WA DoT form MR9B (vehicle transfer) from a sale contract.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--contract", help="contract image/PDF (uses Claude vision)")
    src.add_argument("--from-json", help="pre-extracted contract JSON (offline)")
    ap.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="blank MR9B PDF")
    ap.add_argument("--outdir", default="output", help="output directory")
    ap.add_argument("--model", default=None, help="override extraction model id")
    args = ap.parse_args(argv)

    out = run(contract=args.contract, from_json=args.from_json,
              template=args.template, outdir=args.outdir, model=args.model)
    s = out.report["summary"]
    print(f"Filled form  : {out.output_pdf}")
    print(f"Report (md)  : {out.report_md}")
    print(f"Report (json): {out.report_json}")
    print(f"Summary: {s['filled']} filled, {s['empty']} empty, "
          f"{s['field_missing']} field-missing, {s['low_confidence']} low-confidence, "
          f"{s['validation_warnings']} warnings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
