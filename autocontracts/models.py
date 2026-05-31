"""Data model for data extracted from a vehicle sale contract.

Every datum is a :class:`Field`: value + confidence (0..1) + a free-text note
explaining how it was derived or why it is uncertain. Carrying confidence/notes
is what lets the pipeline emit a meaningful "what worked / what didn't / what was
uncertain" report instead of a bare dump.

The shape follows the fields that exist on WA DoT form MR9B Part A.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional


@dataclass
class Field:
    value: Optional[str] = None
    confidence: float = 0.0
    note: str = ""

    @property
    def present(self) -> bool:
        return self.value is not None and str(self.value).strip() != ""

    def as_dict(self) -> dict[str, Any]:
        return {"value": self.value, "confidence": self.confidence, "note": self.note}


def F(value: Any = None, confidence: float = 0.0, note: str = "") -> Field:
    if value is not None:
        value = str(value).strip()
        if value == "":
            value = None
    return Field(value=value, confidence=confidence, note=note)


@dataclass
class Vehicle:
    plate_number: Field = field(default_factory=Field)
    year_of_manufacture: Field = field(default_factory=Field)
    make: Field = field(default_factory=Field)
    model: Field = field(default_factory=Field)
    body_type: Field = field(default_factory=Field)
    engine_number: Field = field(default_factory=Field)
    vin: Field = field(default_factory=Field)
    odometer_km: Field = field(default_factory=Field)
    licence_expiry: Field = field(default_factory=Field)  # dd/mm/yyyy
    colour: Field = field(default_factory=Field)           # extra, no MR9B field


@dataclass
class Disposal:
    date: Field = field(default_factory=Field)            # dd/mm/yyyy
    selling_price: Field = field(default_factory=Field)
    dutiable_value: Field = field(default_factory=Field)


@dataclass
class Purchaser:
    family_name: Field = field(default_factory=Field)
    given_names: Field = field(default_factory=Field)
    date_of_birth: Field = field(default_factory=Field)   # dd/mm/yyyy
    drivers_licence: Field = field(default_factory=Field)
    phone: Field = field(default_factory=Field)
    residential_address: Field = field(default_factory=Field)
    residential_suburb: Field = field(default_factory=Field)
    residential_postcode: Field = field(default_factory=Field)
    postal_address: Field = field(default_factory=Field)
    postal_suburb: Field = field(default_factory=Field)
    postal_postcode: Field = field(default_factory=Field)


@dataclass
class Dealer:
    trade_name: Field = field(default_factory=Field)
    licence_number: Field = field(default_factory=Field)
    stock_register_number: Field = field(default_factory=Field)


@dataclass
class ContractData:
    vehicle: Vehicle = field(default_factory=Vehicle)
    disposal: Disposal = field(default_factory=Disposal)
    purchaser: Purchaser = field(default_factory=Purchaser)
    dealer: Dealer = field(default_factory=Dealer)
    source: str = ""
    extractor: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ContractData":
        def block(klass, data):
            data = data or {}
            return klass(**{k: _field(data.get(k)) for k in klass().__dict__})

        return cls(
            vehicle=block(Vehicle, d.get("vehicle")),
            disposal=block(Disposal, d.get("disposal")),
            purchaser=block(Purchaser, d.get("purchaser")),
            dealer=block(Dealer, d.get("dealer")),
            source=d.get("source", ""),
            extractor=d.get("extractor", ""),
        )


def _field(v: Any) -> Field:
    if isinstance(v, dict):
        return Field(value=v.get("value"),
                     confidence=float(v.get("confidence", 0.0) or 0.0),
                     note=v.get("note", ""))
    if v is None:
        return Field()
    return F(v, confidence=1.0)
