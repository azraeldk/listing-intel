"""RESO Web API payload -> :class:`Listing`.

Works with the two shapes we meet in practice:

* a Bridge Interactive / Trestle record set: ``{"@odata.context": ..., "value": [...]}``
* a bare record or a list of records.

Field names follow the RESO Data Dictionary; a few vendors still emit the older
``MlsStatus`` / ``UnparsedAddress`` pair, so both are accepted.
"""

from __future__ import annotations

import re
from typing import Any

from .models import Address, Listing, Photo

_UNIT_IN_ADDRESS = re.compile(
    r"(?:#|\bUNIT\b|\bAPT\b|\bSUITE\b|\bSTE\b)\s*[-:#]?\s*([A-Z0-9][A-Z0-9-]{0,7})\b",
    re.IGNORECASE,
)


def _index(record: dict[str, Any]) -> dict[str, Any]:
    return {str(key).lower(): value for key, value in record.items()}


def _first(index: dict[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        value = index.get(name.lower())
        if value not in (None, "", [], {}):
            return value
    return default


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list | tuple):
        return ", ".join(str(v) for v in value if v)
    return str(value).strip()


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None


def _integer(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None else None


def records(payload: Any) -> list[dict[str, Any]]:
    """Unwrap an OData envelope, a list, or a single record."""
    if payload is None:
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("value", "@graph", "results", "records", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return [payload]
    raise TypeError(f"unsupported RESO payload: {type(payload)!r}")


def _media(index: dict[str, Any]) -> list[Photo]:
    raw = _first(index, "Media", "Photos", "Images", default=[])
    photos: list[Photo] = []
    if isinstance(raw, list):
        for position, item in enumerate(raw):
            if isinstance(item, str):
                photos.append(Photo(url=item, order=position))
                continue
            if not isinstance(item, dict):
                continue
            media_index = _index(item)
            url = _text(_first(media_index, "MediaURL", "Url", "URL", "src"))
            if not url:
                continue
            order = _integer(_first(media_index, "MediaOrder", "Order", "Position"))
            photos.append(
                Photo(
                    url=url,
                    order=order if order is not None else position,
                    key=_text(_first(media_index, "MediaKey", "Key", "Id")),
                    caption=_text(_first(media_index, "ShortDescription", "Caption", "Title")),
                    width=_integer(_first(media_index, "ImageWidth", "Width")),
                    height=_integer(_first(media_index, "ImageHeight", "Height")),
                )
            )
    photos.sort(key=lambda photo: photo.order)
    return photos


def _address(index: dict[str, Any], unparsed: str) -> Address:
    street_number = _text(_first(index, "StreetNumber", "StreetNumberNumeric"))
    street_name = " ".join(
        part
        for part in (
            _text(_first(index, "StreetDirPrefix")),
            _text(_first(index, "StreetName")),
            _text(_first(index, "StreetSuffix")),
            _text(_first(index, "StreetDirSuffix")),
        )
        if part
    )
    unit = _text(_first(index, "UnitNumber", "Unit", "ApartmentNumber"))

    if unparsed:
        if not street_number:
            head = unparsed.split(",")[0].strip()
            pieces = head.split()
            if pieces and pieces[0].isdigit():
                street_number = pieces[0]
                if not street_name:
                    street_name = " ".join(pieces[1:])
        if not unit:
            match = _UNIT_IN_ADDRESS.search(unparsed)
            if match:
                unit = match.group(1)

    return Address(
        street_number=street_number,
        street_name=street_name,
        unit=unit,
        city=_text(_first(index, "City", "AddressCity")),
        state=_text(_first(index, "StateOrProvince", "State")),
        postal_code=_text(_first(index, "PostalCode", "Zip")),
        country=_text(_first(index, "Country", default="US")) or "US",
    )


def listing_from_reso(
    record: dict[str, Any],
    source_url: str = "",
    include_raw: bool = False,
) -> Listing:
    """Map one RESO record.

    ``include_raw=False`` (the default) leaves ``raw`` empty: the full source record
    carries agent contact details and private remarks, and nothing downstream needs
    it. Pass ``include_raw=True`` only for a local debug run that never leaves the
    machine.
    """
    index = _index(record)
    unparsed = _text(_first(index, "UnparsedAddress", "Address", "FullAddress"))
    address = _address(index, unparsed)

    living_area = _number(_first(index, "LivingArea", "BuildingAreaTotal"))
    area_units = _text(_first(index, "LivingAreaUnits", "AreaUnits")).lower()
    living_area_m2 = None
    living_area_sf = living_area
    if living_area is not None and ("meter" in area_units or area_units in {"m2", "sqm"}):
        living_area_m2 = living_area
        living_area_sf = None

    listing = Listing(
        listing_id=_text(_first(index, "ListingId", "ListingID", "MLSNumber")),
        listing_key=_text(_first(index, "ListingKey", "ListingKeyNumeric", "Id")),
        source="reso",
        source_url=source_url,
        property_type=_text(_first(index, "PropertyType", "PropertySubType")),
        property_sub_type=_text(_first(index, "PropertySubType")),
        standard_status=_text(_first(index, "StandardStatus", "MlsStatus")),
        mls_status=_text(_first(index, "MlsStatus", "StandardStatus")),
        address=address,
        unit=address.unit,
        beds=_number(_first(index, "BedroomsTotal", "Bedrooms")),
        baths_total=_number(
            _first(index, "BathroomsTotalInteger", "BathroomsTotalDecimal", "BathroomsTotal")
        ),
        baths_full=_integer(_first(index, "BathroomsFull")),
        baths_half=_integer(_first(index, "BathroomsHalf")),
        living_area_sf=living_area_sf,
        living_area_m2_value=living_area_m2,
        lot_size_sf=_number(_first(index, "LotSizeSquareFeet", "LotSizeArea")),
        list_price=_number(_first(index, "ListPrice")),
        close_price=_number(_first(index, "ClosePrice")),
        year_built=_integer(_first(index, "YearBuilt")),
        subdivision=_text(_first(index, "SubdivisionName", "Subdivision")),
        building_name=_text(_first(index, "BuildingName", "Building")),
        latitude=_number(_first(index, "Latitude")),
        longitude=_number(_first(index, "Longitude")),
        public_remarks=_text(_first(index, "PublicRemarks", "Remarks", "Description")),
        photos=_media(index),
        extra={
            "property_class": _text(_first(index, "PropertyClass", "PropertyType")),
            "county": _text(_first(index, "CountyOrParish")),
            "listing_contract_date": _text(_first(index, "ListingContractDate")),
            "close_date": _text(_first(index, "CloseDate")),
            "modification_timestamp": _text(_first(index, "ModificationTimestamp")),
            "photos_count": _integer(_first(index, "PhotosCount")),
            "source_system_key": _text(_first(index, "SourceSystemKey")),
        },
        raw=record if include_raw else {},
    )
    return listing


def listings_from_reso(
    payload: Any,
    source_url: str = "",
    include_raw: bool = False,
) -> list[Listing]:
    return [
        listing_from_reso(record, source_url=source_url, include_raw=include_raw)
        for record in records(payload)
    ]
