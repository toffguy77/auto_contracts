"""Fill the MR9B AcroForm by setting its named fields.

The MR9B is a real fillable form (122 widgets across its carbon-copy pages), so
we set field values directly rather than overlaying text — far more robust than
coordinate guessing. Three wrinkles are handled here:

1. **Robust name matching.** Field names carry quirks (``CHASSISVIN NUMBER``,
   ``DEALER'S LICENCE NUMBER1``). We match on a normalised key (upper-cased,
   alphanumerics only) so minor punctuation/spacing differences don't break.
2. **Split dates.** Each date is three boxes — ``DAY*`` / ``MONTH*`` / ``YEAR*``.
   For a given date label we find the nearest DAY/MONTH/YEAR widgets at run time,
   so we never hard-code which numbered triple means which date.
3. **Per-address suburb/postcode.** ``SUBURB*`` / ``POSTCODE*`` repeat per
   address block; we resolve them by proximity to the relevant address widget.

The same field name appears on multiple carbon-copy pages, so setting it fills
every copy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable, Optional

import fitz

from .models import ContractData, Field


@dataclass
class FillResult:
    key: str
    label: str
    status: str            # filled | empty | field_missing
    value: Optional[str] = None
    confidence: float = 0.0
    note: str = ""
    field_name: str = ""


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


# (key, human label, MR9B field name, getter) — plain text fields.
TEXT_FIELDS: list[tuple] = [
    ("plate", "Plate number", "PLATE NUMBER", lambda c: c.vehicle.plate_number),
    ("year_mfg", "Year of manufacture", "YEAR OF MANUFACTURE", lambda c: c.vehicle.year_of_manufacture),
    ("make", "Make", "MAKE", lambda c: c.vehicle.make),
    ("model", "Model", "MODEL", lambda c: c.vehicle.model),
    ("body_type", "Body type", "BODY TYPE", lambda c: c.vehicle.body_type),
    ("engine", "Engine number", "ENGINE NUMBER", lambda c: c.vehicle.engine_number),
    ("vin", "Chassis/VIN number", "CHASSISVIN NUMBER", lambda c: c.vehicle.vin),
    ("odometer", "Odometer reading", "ODOMETER READING", lambda c: c.vehicle.odometer_km),
    ("selling_price", "Selling price", "SELLING PRICE1", lambda c: c.disposal.selling_price),
    ("dutiable_value", "Dutiable value", "DUTIABLE VALUE", lambda c: c.disposal.dutiable_value),
    ("family_name", "Purchaser family name", "PURCHASERS FULL NAME FAMILY NAME",
     lambda c: c.purchaser.family_name),
    ("given_names", "Purchaser given names", "GIVEN NAMES", lambda c: c.purchaser.given_names),
    ("drivers_licence", "Drivers licence number", "DRIVERS LICENCE NUMBER",
     lambda c: c.purchaser.drivers_licence),
    ("phone", "Contact phone number", "CONTACT PHONE NUMBER1", lambda c: c.purchaser.phone),
    ("res_address", "Residential address", "RESIDENTIAL ADDRESS1",
     lambda c: c.purchaser.residential_address),
    ("postal_address", "Postal address", "POSTAL ADDRESS1", lambda c: c.purchaser.postal_address),
    ("dealer_licence", "Dealer's licence number", "DEALERS LICENCE NUMBER1",
     lambda c: c.dealer.licence_number),
    ("stock_register", "Stock register number", "STOCK REGISTER NUMBER",
     lambda c: c.dealer.stock_register_number),
]

# (key, human label, date label on the form, getter) — dd/mm/yyyy split fields.
DATE_FIELDS: list[tuple] = [
    ("dob", "Date of birth", "DATE OF BIRTH", lambda c: c.purchaser.date_of_birth),
    ("disposal_date", "Date of disposal", "DATE OF DISPOSAL", lambda c: c.disposal.date),
    ("licence_expiry", "Licence expiry date", "LICENCE EXPIRY DATE", lambda c: c.vehicle.licence_expiry),
]

# (key, human label, reference address field, suburb getter, postcode getter)
ADDRESS_GROUPS: list[tuple] = [
    ("res_suburb_pc", "Residential suburb/postcode", "RESIDENTIAL ADDRESS1",
     lambda c: c.purchaser.residential_suburb, lambda c: c.purchaser.residential_postcode),
    ("postal_suburb_pc", "Postal suburb/postcode", "POSTAL ADDRESS1",
     lambda c: c.purchaser.postal_suburb, lambda c: c.purchaser.postal_postcode),
]


def _label_bbox(page, phrase):
    toks = phrase.upper().split()
    ws = page.get_text("words")
    for i in range(len(ws)):
        ok = all(i + k < len(ws) and abs(ws[i + k][1] - ws[i][1]) < 3
                 and ws[i + k][4].upper().rstrip(":") == toks[k] for k in range(len(toks)))
        if ok:
            seg = ws[i:i + len(toks)]
            return (min(w[0] for w in seg), min(w[1] for w in seg),
                    max(w[2] for w in seg), max(w[3] for w in seg))
    return None


def _nearest(widgets, prefix, x, y, require_below=False):
    cands = [w for w in widgets if _norm(w.field_name).startswith(_norm(prefix))]
    if require_below:
        cands = [w for w in cands if w.rect.y0 >= y - 3]
    if not cands:
        return None
    return min(cands, key=lambda w: (w.rect.x0 - x) ** 2 + (w.rect.y0 - y) ** 2)


def _split_date(value: str):
    m = re.match(r"^\s*(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})\s*$", value)
    if not m:
        return None
    d, mth, y = m.groups()
    return d.zfill(2), mth.zfill(2), (y if len(y) == 4 else "20" + y)


def build_plan(doc: "fitz.Document", data: ContractData):
    """Return (plan, results) where plan maps {normalised field name -> value}."""
    page = doc[0]
    widgets = list(page.widgets())
    by_norm = {_norm(w.field_name): w.field_name for w in widgets}
    plan: dict[str, str] = {}
    results: list[FillResult] = []

    def add(key, label, field_name, value, fld: Field):
        nm = _norm(field_name)
        if nm not in by_norm:
            results.append(FillResult(key, label, "field_missing", value=value,
                                      confidence=fld.confidence,
                                      note=f"field '{field_name}' not on form"))
            return
        plan[nm] = value
        results.append(FillResult(key, label, "filled", value=value,
                                  confidence=fld.confidence, note=fld.note,
                                  field_name=by_norm[nm]))

    # plain text fields
    for key, label, field_name, getter in TEXT_FIELDS:
        fld = getter(data)
        if not (fld and fld.present):
            results.append(FillResult(key, label, "empty", note=fld.note if fld else ""))
            continue
        add(key, label, field_name, fld.value, fld)

    # split dates
    for key, label, date_label, getter in DATE_FIELDS:
        fld = getter(data)
        if not (fld and fld.present):
            results.append(FillResult(key, label, "empty", note=fld.note if fld else ""))
            continue
        parts = _split_date(fld.value)
        if not parts:
            results.append(FillResult(key, label, "field_missing", value=fld.value,
                                      confidence=fld.confidence,
                                      note=f"'{fld.value}' is not a dd/mm/yyyy date"))
            continue
        lb = _label_bbox(page, date_label)
        if not lb:
            results.append(FillResult(key, label, "field_missing", value=fld.value,
                                      confidence=fld.confidence,
                                      note=f"date label '{date_label}' not found"))
            continue
        ax, ay = lb[2], lb[1]  # right edge / top of the label
        # Anchor on the DAY box nearest the label, then take the MONTH and YEAR
        # boxes nearest *that* DAY box, so the three always form one consistent
        # triple even if another date's boxes sit nearby.
        day_w = _nearest(widgets, "DAY", ax, ay)
        if day_w is None:
            results.append(FillResult(key, label, "field_missing", value=fld.value,
                                      confidence=fld.confidence,
                                      note="could not locate the DAY box"))
            continue
        dx, dy = day_w.rect.x0, day_w.rect.y0
        trio = {"DAY": day_w,
                "MONTH": _nearest(widgets, "MONTH", dx, dy),
                "YEAR": _nearest(widgets, "YEAR", dx, dy)}
        if not all(trio.values()):
            results.append(FillResult(key, label, "field_missing", value=fld.value,
                                      confidence=fld.confidence,
                                      note="could not locate DAY/MONTH/YEAR boxes"))
            continue
        d, mth, y = parts
        for prefix, val in (("DAY", d), ("MONTH", mth), ("YEAR", y)):
            plan[_norm(trio[prefix].field_name)] = val
        results.append(FillResult(key, label, "filled", value=fld.value,
                                  confidence=fld.confidence, note=fld.note,
                                  field_name="/".join(trio[p].field_name for p in ("DAY", "MONTH", "YEAR"))))

    # suburb / postcode resolved by proximity to their address field
    for key, label, ref_field, suburb_getter, pc_getter in ADDRESS_GROUPS:
        suburb, postcode = suburb_getter(data), pc_getter(data)
        if not ((suburb and suburb.present) or (postcode and postcode.present)):
            results.append(FillResult(key, label, "empty"))
            continue
        ref = next((w for w in widgets if _norm(w.field_name) == _norm(ref_field)), None)
        if ref is None:
            results.append(FillResult(key, label, "field_missing",
                                      note=f"reference field '{ref_field}' not found"))
            continue
        rx, ry = ref.rect.x0, ref.rect.y0
        notes = []
        names = []
        if suburb and suburb.present:
            w = _nearest(widgets, "SUBURB", rx, ry, require_below=True)
            if w:
                plan[_norm(w.field_name)] = suburb.value
                names.append(w.field_name)
        if postcode and postcode.present:
            w = _nearest(widgets, "POSTCODE", rx, ry, require_below=True)
            if w:
                plan[_norm(w.field_name)] = postcode.value
                names.append(w.field_name)
        val = ", ".join(v.value for v in (suburb, postcode) if v and v.present)
        conf = min((v.confidence for v in (suburb, postcode) if v and v.present), default=0.0)
        results.append(FillResult(key, label, "filled" if names else "field_missing",
                                  value=val, confidence=conf, note="; ".join(notes),
                                  field_name=" + ".join(names)))

    return plan, results


def fill_form(data: ContractData, template_path: str | Path, output_path: str | Path):
    """Fill every copy of every planned field and save. Returns FillResults."""
    try:
        doc = fitz.open(str(template_path))
    except Exception as e:
        raise RuntimeError(f"Failed to open template PDF {template_path}: {e}") from e
    plan, results = build_plan(doc, data)

    for page in doc:
        for w in page.widgets():
            if w.field_type_string in ("Text",) and _norm(w.field_name) in plan:
                w.field_value = plan[_norm(w.field_name)]
                w.update()

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    doc.close()
    return results


def read_back(pdf_path: str | Path) -> dict[str, str]:
    """Read filled field values back out of a PDF (for verification/tests)."""
    try:
        doc = fitz.open(str(pdf_path))
    except Exception as e:
        raise RuntimeError(f"Failed to open PDF {pdf_path}: {e}") from e
    out: dict[str, str] = {}
    for page in doc:
        for w in page.widgets():
            if w.field_value:
                out[w.field_name] = w.field_value
    return out
