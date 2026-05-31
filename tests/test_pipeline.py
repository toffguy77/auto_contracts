"""Offline end-to-end tests (no API key).

These assert the *semantics* of the fill (right values in the right fields,
consistent date triples, per-address suburb/postcode), so they catch
mis-mapping, not just "something got written".
"""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from autocontracts.pipeline import run            # noqa: E402
from autocontracts.acroform import read_back, fill_form, TEXT_FIELDS, DATE_FIELDS  # noqa: E402
from autocontracts.extract import load_json       # noqa: E402
from autocontracts.models import ContractData     # noqa: E402

FIXTURE = ROOT / "samples" / "contract_alfa.json"


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    return run(from_json=str(FIXTURE), outdir=str(tmp_path_factory.mktemp("o")))


@pytest.fixture(scope="module")
def rb(out):
    return read_back(out.output_pdf)


def test_no_field_missing(out):
    assert out.report["summary"]["field_missing"] == 0, out.report["field_missing"]


def test_text_fields(rb):
    assert rb.get("PLATE NUMBER") == "1FCW483"
    assert rb.get("MAKE") == "Alfa Romeo"
    assert rb.get("MODEL", "").startswith("Giulia")
    assert rb.get("ODOMETER READING") == "9522"
    assert rb.get("SELLING PRICE1") == "66030.00"
    assert rb.get("DUTIABLE VALUE") == "66030.00"
    assert rb.get("PURCHASERS FULL NAME FAMILY NAME") == "Tan"
    assert rb.get("GIVEN NAMES") == "Leong"
    assert rb.get("DRIVERS LICENCE NUMBER") == "3532219"
    assert rb.get("CONTACT PHONE NUMBER1") == "0407 316 506"
    assert rb.get("CHASSISVIN NUMBER") == "ZAREAELN1P7680702"
    assert rb.get("RESIDENTIAL ADDRESS1") == "47 Meriwa St"
    assert rb.get("POSTAL ADDRESS1") == "47 Meriwa St"


def test_dates_are_split_correctly(rb):
    # DOB 11/08/1970, disposal 11/05/2026, licence expiry 26/06/2026.
    # Match only the date triples (DAY1.., MONTH1.., YEAR1..), not the separate
    # "YEAR OF MANUFACTURE" text field.
    def vals(prefix):
        return sorted(v for k, v in rb.items() if re.match(prefix + r"\d", k))
    assert vals("DAY") == ["11", "11", "26"]
    assert vals("MONTH") == ["05", "06", "08"]
    assert vals("YEAR") == ["1970", "2026", "2026"]


def test_address_groups(rb):
    assert sorted(v for k, v in rb.items() if k.startswith("SUBURB")) == ["Nedlands", "Nedlands"]
    assert sorted(v for k, v in rb.items() if k.startswith("POSTCODE")) == ["6009", "6009"]


def test_name_ambiguity_flagged_low_confidence(out):
    assert "family_name" in out.report["low_confidence"]
    assert "given_names" in out.report["low_confidence"]


def test_load_json_clear_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_json(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json")
    with pytest.raises(ValueError):
        load_json(bad)


def test_fill_form_missing_template_clear_error(tmp_path):
    with pytest.raises(RuntimeError):
        fill_form(ContractData(), tmp_path / "missing.pdf", tmp_path / "out.pdf")
