"""Extractors: raw contract (image/PDF) -> :class:`ContractData`.

Three production backends plus an offline replay path. They all return the same
:class:`ContractData`, so everything downstream is provider-agnostic:

* :class:`ClaudeVisionExtractor` — Anthropic API. Needs ``anthropic`` +
  ``ANTHROPIC_API_KEY``. Accepts images and PDFs natively.
* :class:`OpenAIExtractor` — OpenAI-compatible chat-completions API. Needs
  ``openai``. Used both for OpenAI proper (``OPENAI_API_KEY``) and for OpenRouter
  (``OPENROUTER_API_KEY`` + OpenRouter base URL) — they share the same wire
  format, only the base URL / key / model differ. PDFs are rendered to page
  images first (the chat-completions image input does not accept PDFs).
* :func:`load_json` — deterministic offline path that replays a saved extraction,
  so the pipeline (and its tests) run with no API key.

:func:`make_extractor` picks a backend automatically from whichever API key is
present in the environment (Anthropic > OpenAI > OpenRouter), or honours an
explicit ``provider``.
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

DEFAULT_ANTHROPIC_MODEL = os.environ.get("AUTOCONTRACTS_MODEL", "claude-opus-4-8")
DEFAULT_OPENAI_MODEL = os.environ.get("AUTOCONTRACTS_OPENAI_MODEL", "gpt-4o")
DEFAULT_OPENROUTER_MODEL = os.environ.get(
    "AUTOCONTRACTS_OPENROUTER_MODEL", "openai/gpt-4o")
OPENROUTER_BASE_URL = os.environ.get(
    "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

# Image formats we will pass straight through; anything else (e.g. a PDF) gets
# rendered to PNG pages first.
_PASSTHROUGH_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


# --------------------------------------------------------------------------- #
# Offline path
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #
def _strip_json(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:]
    a, b = text.find("{"), text.rfind("}")
    return text[a:b + 1].strip() if a != -1 and b != -1 else text


def _require_file(contract_path: str | Path) -> Path:
    path = Path(contract_path)
    if not path.is_file():
        raise FileNotFoundError(f"Contract file not found: {path}")
    return path


def _render_pdf_to_pngs(path: Path, dpi: int = 170) -> list[bytes]:
    """Render every page of a PDF to PNG bytes (for providers that lack PDF input)."""
    import fitz  # PyMuPDF, already a core dependency
    out: list[bytes] = []
    with fitz.open(str(path)) as doc:
        for page in doc:
            out.append(page.get_pixmap(dpi=dpi).tobytes("png"))
    return out


def _image_payloads(path: Path) -> list[tuple[str, str]]:
    """Return [(media_type, base64)] for a contract.

    A PDF is rendered to one payload per page; an image is passed through as-is.
    """
    if path.suffix.lower() == ".pdf":
        return [("image/png", base64.standard_b64encode(png).decode())
                for png in _render_pdf_to_pngs(path)]
    media_type = mimetypes.guess_type(str(path))[0] or "image/jpeg"
    b64 = base64.standard_b64encode(path.read_bytes()).decode()
    return [(media_type, b64)]


# --------------------------------------------------------------------------- #
# Anthropic
# --------------------------------------------------------------------------- #
def _anthropic_content_block(path: Path) -> dict:
    if path.suffix.lower() == ".pdf":
        media_type, kind = "application/pdf", "document"
    else:
        media_type = mimetypes.guess_type(str(path))[0] or "image/jpeg"
        kind = "image"
    b64 = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": kind,
            "source": {"type": "base64", "media_type": media_type, "data": b64}}


class ClaudeVisionExtractor:
    provider = "anthropic"

    def __init__(self, model: Optional[str] = None, api_key: Optional[str] = None):
        self.model = model or DEFAULT_ANTHROPIC_MODEL
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")

    def extract(self, contract_path: str | Path) -> ContractData:
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Install 'anthropic' or use --from-json for offline runs.") from e
        if not self.api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set; or use --from-json.")
        path = _require_file(contract_path)
        client = anthropic.Anthropic(api_key=self.api_key)
        resp = client.messages.create(
            model=self.model, max_tokens=2000, system=EXTRACTION_SYSTEM,
            messages=[{"role": "user",
                       "content": [_anthropic_content_block(path),
                                   {"type": "text", "text": EXTRACTION_USER}]}],
        )
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        cd = ContractData.from_dict(json.loads(_strip_json(text)))
        cd.extractor = f"claude-vision:{self.model}"
        cd.source = str(path)
        return cd


# --------------------------------------------------------------------------- #
# OpenAI / OpenRouter (shared chat-completions wire format)
# --------------------------------------------------------------------------- #
class OpenAIExtractor:
    """Extractor for any OpenAI-compatible chat-completions endpoint.

    The same class serves OpenAI (default base URL) and OpenRouter (set
    ``base_url`` to the OpenRouter endpoint and use an OpenRouter key/model).
    """

    def __init__(self, model: Optional[str] = None, api_key: Optional[str] = None,
                 base_url: Optional[str] = None, provider: str = "openai"):
        self.provider = provider
        if provider == "openrouter":
            self.model = model or DEFAULT_OPENROUTER_MODEL
            self.api_key = api_key or os.environ.get("OPENROUTER_API_KEY")
            self.base_url = base_url or OPENROUTER_BASE_URL
            self._key_env = "OPENROUTER_API_KEY"
        else:
            self.model = model or DEFAULT_OPENAI_MODEL
            self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
            self.base_url = base_url  # None -> openai default
            self._key_env = "OPENAI_API_KEY"

    def _build_messages(self, path: Path) -> list[dict]:
        """Assemble the chat-completions messages (separated for testability)."""
        content: list[dict] = [{"type": "text", "text": EXTRACTION_USER}]
        for media_type, b64 in _image_payloads(path):
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:{media_type};base64,{b64}"}})
        return [{"role": "system", "content": EXTRACTION_SYSTEM},
                {"role": "user", "content": content}]

    def extract(self, contract_path: str | Path) -> ContractData:
        try:
            import openai
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Install 'openai' or use --from-json for offline runs.") from e
        if not self.api_key:
            raise RuntimeError(f"{self._key_env} is not set; or use --from-json.")
        path = _require_file(contract_path)
        client = openai.OpenAI(api_key=self.api_key, base_url=self.base_url)
        resp = client.chat.completions.create(
            model=self.model, max_tokens=2000,
            response_format={"type": "json_object"},
            messages=self._build_messages(path),
        )
        text = resp.choices[0].message.content or ""
        cd = ContractData.from_dict(json.loads(_strip_json(text)))
        cd.extractor = f"{self.provider}:{self.model}"
        cd.source = str(path)
        return cd


# --------------------------------------------------------------------------- #
# Provider selection
# --------------------------------------------------------------------------- #
def _detect_provider() -> str:
    """Pick a provider from whichever API key is present (Anthropic > OpenAI > OpenRouter)."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    if os.environ.get("OPENROUTER_API_KEY"):
        return "openrouter"
    raise RuntimeError(
        "No API key found. Set one of ANTHROPIC_API_KEY / OPENAI_API_KEY / "
        "OPENROUTER_API_KEY, pass --provider explicitly, or use --from-json.")


def make_extractor(provider: Optional[str] = None, model: Optional[str] = None):
    """Return an extractor for ``provider`` (or auto-detected from the environment)."""
    provider = (provider or "auto").lower()
    if provider == "auto":
        provider = _detect_provider()
    if provider == "anthropic":
        return ClaudeVisionExtractor(model=model)
    if provider in ("openai", "openrouter"):
        return OpenAIExtractor(model=model, provider=provider)
    raise ValueError(f"Unknown provider: {provider!r}")
