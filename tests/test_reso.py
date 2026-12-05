from __future__ import annotations

import json

from listing_intel.reso import listing_from_reso, listings_from_reso, records

#: Synthetic record. Field names follow the RESO Data Dictionary; every value is
#: invented, so the test carries no client data.
BRIDGE_RECORD = {
    "ListingId": "A00000001",
    "ListingKey": "000000001",
    "StandardStatus": "Active",
    "PropertyType": "Residential",
    "PropertySubType": "Condominium",
    "UnparsedAddress": "7600 Bayline Dr #1206, Bayline, FL 33000",
    "StreetNumber": "7600",
    "StreetName": "Bayline Dr",
    "City": "Bayline",
    "StateOrProvince": "FL",
    "PostalCode": "33000",
    "BedroomsTotal": 2,
    "BathroomsTotalInteger": 2,
    "BathroomsFull": 2,
    "BathroomsHalf": 0,
    "LivingArea": 1245,
    "LivingAreaUnits": "Square Feet",
    "ListPrice": 500000,
    "YearBuilt": 2020,
    "SubdivisionName": "BAYLINE TOWER",
    "PublicRemarks": "Corner unit with water views.",
    "Media": [
        {"MediaURL": "https://cdn.example/2.jpg", "MediaOrder": 2, "MediaKey": "b"},
        {"MediaURL": "https://cdn.example/1.jpg", "MediaOrder": 1, "MediaKey": "a"},
    ],
}


def test_records_unwraps_odata() -> None:
    assert records({"@odata.context": "x", "value": [{"A": 1}]}) == [{"A": 1}]
    assert records([{"A": 1}]) == [{"A": 1}]
    assert records({"A": 1}) == [{"A": 1}]


def test_listing_maps_core_fields() -> None:
    listing = listing_from_reso(BRIDGE_RECORD)
    assert listing.listing_id == "A00000001"
    assert listing.standard_status == "Active"
    assert listing.beds == 2
    assert listing.baths_total == 2
    assert listing.living_area_sqft == 1245
    assert round(listing.living_area_m2 or 0, 1) == 115.7
    assert listing.address.unit == "1206"
    assert listing.address.city == "Bayline"
    assert listing.address.line1 == "7600 Bayline Dr"


def test_media_is_sorted_by_order() -> None:
    listing = listing_from_reso(BRIDGE_RECORD)
    assert [photo.url for photo in listing.photos] == [
        "https://cdn.example/1.jpg",
        "https://cdn.example/2.jpg",
    ]


def test_unit_falls_back_to_unparsed_address() -> None:
    record = dict(BRIDGE_RECORD)
    record.pop("UnparsedAddress")
    record["UnparsedAddress"] = "7600 Bayline Dr Unit 1206, Bayline FL"
    listing = listing_from_reso(record)
    assert listing.address.unit == "1206"


def test_metric_area_is_converted() -> None:
    record = dict(BRIDGE_RECORD)
    record["LivingAreaUnits"] = "Square Meters"
    record["LivingArea"] = 115.7
    listing = listing_from_reso(record)
    assert listing.living_area_m2 == 115.7
    assert round(listing.living_area_sqft or 0) == 1245


def test_trestle_style_aliases() -> None:
    record = {
        "ListingKey": "abc",
        "MlsStatus": "Closed",
        "UnparsedAddress": "1 Main St Apt 5, Bayline FL",
        "BedroomsTotal": 2,
        "LivingArea": 900,
    }
    listing = listing_from_reso(record)
    assert listing.listing_key == "abc"
    assert listing.standard_status == "Closed"
    assert listing.living_area_sqft == 900


def test_listings_from_reso_roundtrip() -> None:
    payload = {"value": [BRIDGE_RECORD]}
    listings = listings_from_reso(payload)
    assert len(listings) == 1
    data = listings[0].to_dict()
    restored = type(listings[0]).from_dict(json.loads(json.dumps(data)))
    assert restored.living_area_m2 == listings[0].living_area_m2
    assert restored.address.unit == "1206"


def test_raw_record_is_not_kept_by_default() -> None:
    listing = listing_from_reso(BRIDGE_RECORD)
    assert listing.raw == {}
    assert listing.to_dict()["raw"] == {}


def test_raw_record_is_opt_in() -> None:
    listing = listing_from_reso(BRIDGE_RECORD, include_raw=True)
    assert listing.raw["ListingId"] == "A00000001"


def test_private_fields_never_reach_the_serialized_listing() -> None:
    record = dict(BRIDGE_RECORD)
    record.update(
        {
            "PrivateRemarks": "Seller will take 480k, do not share.",
            "ListAgentEmail": "agent@example.com",
            "ListAgentDirectPhone": "+1-555-0100",
            "LockBoxSerialNumber": "CB-4411",
            "ListOfficeName": "Example Realty",
        }
    )
    payload = json.dumps(listing_from_reso(record).to_dict())
    for secret in (
        "480k",
        "agent@example.com",
        "+1-555-0100",
        "CB-4411",
        "Example Realty",
        "PrivateRemarks",
        "ListAgentEmail",
        "LockBoxSerialNumber",
        "ListOfficeName",
    ):
        assert secret not in payload
