"""Offline unit tests for provider selection and request assembly.

No network calls and no API keys: we test the parts we own — which backend is
chosen, how the OpenAI-compatible request is built, and that PDFs are rendered to
image payloads. The actual API round-trip is out of scope for offline CI.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from autocontracts.extract import (  # noqa: E402
    ClaudeVisionExtractor,
    OpenAIExtractor,
    make_extractor,
    _image_payloads,
)

TEMPLATE = ROOT / "forms" / "mr9b.pdf"  # a real multi-page PDF to render


@pytest.fixture(autouse=True)
def clear_keys(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(k, raising=False)


def test_explicit_provider_selection():
    assert isinstance(make_extractor(provider="anthropic"), ClaudeVisionExtractor)
    oai = make_extractor(provider="openai")
    assert isinstance(oai, OpenAIExtractor) and oai.provider == "openai"
    orr = make_extractor(provider="openrouter")
    assert isinstance(orr, OpenAIExtractor) and orr.provider == "openrouter"


def test_unknown_provider_rejected():
    with pytest.raises(ValueError):
        make_extractor(provider="bogus")


def test_auto_detect_prefers_anthropic(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("OPENAI_API_KEY", "y")
    assert isinstance(make_extractor(), ClaudeVisionExtractor)


def test_auto_detect_openai_then_openrouter(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "y")
    assert make_extractor().provider == "openai"
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setenv("OPENROUTER_API_KEY", "z")
    assert make_extractor().provider == "openrouter"


def test_auto_detect_no_keys_errors():
    with pytest.raises(RuntimeError):
        make_extractor()


def test_openrouter_uses_openrouter_base_url():
    ext = OpenAIExtractor(provider="openrouter")
    assert ext.base_url and "openrouter.ai" in ext.base_url


def test_openai_messages_shape_for_image(tmp_path):
    img = tmp_path / "c.png"
    # 1x1 transparent PNG
    img.write_bytes(bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
        "890000000a49444154789c6360000002000154a24f9b0000000049454e44ae426082"))
    msgs = OpenAIExtractor(provider="openai")._build_messages(img)
    assert msgs[0]["role"] == "system"
    user = msgs[1]
    assert user["role"] == "user"
    kinds = [part["type"] for part in user["content"]]
    assert "text" in kinds and "image_url" in kinds
    url = next(p["image_url"]["url"] for p in user["content"] if p["type"] == "image_url")
    assert url.startswith("data:image/png;base64,")


def test_pdf_renders_to_one_payload_per_page():
    payloads = _image_payloads(TEMPLATE)
    # MR9B is a 4-page carbon-copy PDF -> one PNG payload per page.
    assert len(payloads) == 4
    assert all(mt == "image/png" and b64 for mt, b64 in payloads)
