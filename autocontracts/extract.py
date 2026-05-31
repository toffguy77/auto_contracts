"""Extractors: raw contract (image/PDF) -> :class:`ContractData`.

* :class:`ClaudeVisionExtractor` — production path. Sends the contract to the
  Anthropic API and parses the returned JSON. Needs ``anthropic`` + an
  ``ANTHROPIC_API_KEY``.
* :func:`load_json` — deterministic offline path that replays a saved extraction,
  so the pipeline (and its tests) run with no API key.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
from pathlib import Path
from typing import Optional

from .models import ContractData
from .prompts import EXTRACTION_SYSTEM, EXTRACTION_USER

DEFAULT_MODEL = os.environ.get("AUTOCONTRACTS_MODEL", "claude-opus-4-8")


def load_json(path: str | Path) -> ContractData:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Extraction JSON not found: {p}")
    try:
        data = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in {p}: {e}") from e
    cd = ContractData.from_dict(data)
    cd.extractor = cd.extractor or f"json:{p.name}"
    cd.source = cd.source or str(p)
    return cd


def _content_block(path: Path) -> dict:
    if path.suffix.lower() == ".pdf":
        media_type, kind = "application/pdf", "document"
    else:
        media_type = mimetypes.guess_type(str(path))[0] or "image/jpeg"
        kind = "image"
    b64 = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": kind,
            "source": {"type": "base64", "media_type": media_type, "data": b64}}


def _strip_json(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:]
    a, b = text.find("{"), text.rfind("}")
    return text[a:b + 1].strip() if a != -1 and b != -1 else text


class ClaudeVisionExtractor:
    def __init__(self, model: str = DEFAULT_MODEL, api_key: Optional[str] = None):
        self.model = model
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")

    def extract(self, contract_path: str | Path) -> ContractData:
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Install 'anthropic' or use --from-json for offline runs.") from e
        if not self.api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set; or use --from-json.")
        path = Path(contract_path)
        if not path.is_file():
            raise FileNotFoundError(f"Contract file not found: {path}")
        client = anthropic.Anthropic(api_key=self.api_key)
        resp = client.messages.create(
            model=self.model, max_tokens=2000, system=EXTRACTION_SYSTEM,
            messages=[{"role": "user",
                       "content": [_content_block(path), {"type": "text", "text": EXTRACTION_USER}]}],
        )
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        cd = ContractData.from_dict(json.loads(_strip_json(text)))
        cd.extractor = f"claude-vision:{self.model}"
        cd.source = str(path)
        return cd
