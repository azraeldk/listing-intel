"""Data model shared by every source and pipeline stage.

Kept intentionally small: it carries what the two downstream stages actually
consume (text anchor, address, areas, photos) and parks anything provider
specific in ``extra`` / ``raw``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

SQFT_TO_M2 = 0.09290304


@dataclass(slots=True)
class Address:
    street_number: str = ""
    street_name: str = ""
    unit: str = ""
    city: str = ""
    state: str = ""
    postal_code: str = ""
    country: str = "US"

    @property
    def line1(self) -> str:
        return " ".join(p for p in (self.street_number, self.street_name) if p).strip()

    @property
    def one_line(self) -> str:
        city_line = " ".join(p for p in (self.state, self.postal_code) if p)
        parts = [
            self.line1,
            f"Unit {self.unit}" if self.unit else "",
            self.city,
            city_line,
        ]
        return ", ".join(p for p in parts if p)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Photo:
    url: str
    order: int = 0
    key: str = ""
    caption: str = ""
    width: int | None = None
    height: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Listing:
    """A normalized listing, whatever the source was."""

    listing_id: str = ""
    listing_key: str = ""
    source: str = "reso"  # "reso" | "web"
    source_url: str = ""

    property_type: str = ""
    property_sub_type: str = ""
    standard_status: str = ""
    mls_status: str = ""

    address: Address = field(default_factory=Address)
    #: Mirrors ``address.unit``; kept as a field so ``Listing(unit="1206")`` works.
    unit: str = ""

    beds: float | None = None
    baths_total: float | None = None
    baths_full: int | None = None
    baths_half: int | None = None

    living_area_sf: float | None = None
    living_area_m2_value: float | None = None
    lot_size_sf: float | None = None

    list_price: float | None = None
    close_price: float | None = None
    year_built: int | None = None

    subdivision: str = ""
    building_name: str = ""
    latitude: float | None = None
    longitude: float | None = None

    public_remarks: str = ""
    photos: list[Photo] = field(default_factory=list)

    extra: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    # ----- derived -----------------------------------------------------

    @property
    def unit_number(self) -> str:
        return (self.address.unit or self.unit or str(self.extra.get("unit", ""))).strip()

    @property
    def living_area_m2(self) -> float | None:
        if self.living_area_m2_value:
            return round(float(self.living_area_m2_value), 2)
        if self.living_area_sf:
            return round(float(self.living_area_sf) * SQFT_TO_M2, 2)
        return None

    @property
    def living_area_sqft(self) -> float | None:
        if self.living_area_sf:
            return float(self.living_area_sf)
        if self.living_area_m2_value:
            return round(float(self.living_area_m2_value) / SQFT_TO_M2, 1)
        return None

    @property
    def title(self) -> str:
        address = self.address.one_line or self.address.line1
        return f"{address} - {self.property_type}".strip(" -")

    def anchor_text(self) -> str:
        """Text the photo facts must add to.

        Everything a reader already sees on the page or in the record belongs
        here, so ``enrich`` can drop facts that are merely restatements.
        """
        parts = [
            self.title,
            self.public_remarks,
            self.subdivision,
            self.building_name,
            str(self.extra.get("remarks", "")),
            str(self.extra.get("page_text", ""))[:20000],
        ]
        return "\n".join(p for p in parts if p)

    # ----- (de)serialization -------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["unit"] = self.unit_number
        data["living_area_m2"] = self.living_area_m2
        data["living_area_sqft"] = self.living_area_sqft
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Listing:
        payload = dict(data)
        address = payload.pop("address", {}) or {}
        photos = payload.pop("photos", []) or []
        payload.pop("living_area_m2", None)
        payload.pop("living_area_sqft", None)
        listing = cls(**{k: v for k, v in payload.items() if k in cls.__dataclass_fields__})
        listing.address = Address(**{k: v for k, v in address.items() if k in Address.__dataclass_fields__})
        listing.photos = [Photo(**{k: v for k, v in p.items() if k in Photo.__dataclass_fields__}) for p in photos]
        return listing
