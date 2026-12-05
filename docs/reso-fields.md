# RESO fields this library reads

Input is a RESO Web API record: either a single object, a list, or an OData envelope
(`{"value": [...]}`). Field lookup is case-insensitive and accepts the aliases below, so
Bridge Interactive, Trestle and older vendor exports all load.

## Identity and status

| Normalized | Aliases |
|---|---|
| `listing_id` | `ListingId`, `ListingID`, `MLSNumber` |
| `listing_key` | `ListingKey`, `ListingKeyNumeric`, `Id` |
| `standard_status` | `StandardStatus`, `MlsStatus` |
| `mls_status` | `MlsStatus`, `StandardStatus` |
| `property_type` | `PropertyType`, `PropertySubType` |
| `property_sub_type` | `PropertySubType` |

## Address

| Normalized | Aliases |
|---|---|
| `street_number` | `StreetNumber`, `StreetNumberNumeric` |
| `street_name` | `StreetName` + `StreetDirPrefix` + `StreetSuffix` + `StreetDirSuffix` |
| `unit` | `UnitNumber`, `Unit`, `ApartmentNumber`, or parsed from `UnparsedAddress` |
| `city` | `City`, `AddressCity` |
| `state` | `StateOrProvince`, `State` |
| `postal_code` | `PostalCode`, `Zip` |
| `country` | `Country` (default `US`) |

## Size

| Normalized | Aliases | Notes |
|---|---|---|
| `living_area_sf` | `LivingArea`, `BuildingAreaTotal` | converted when units are metric |
| `living_area_m2_value` | same fields | used when `LivingAreaUnits` says meters |
| `lot_size_sf` | `LotSizeSquareFeet`, `LotSizeArea` | |
| `beds` | `BedroomsTotal`, `Bedrooms` | |
| `baths_total` | `BathroomsTotalInteger`, `BathroomsTotalDecimal`, `BathroomsTotal` | |
| `baths_full` / `baths_half` | `BathroomsFull` / `BathroomsHalf` | |

Unit detection: `LivingAreaUnits` containing `meter`, `m2` or `sqm` is treated as metric.

## Pricing and dates

| Normalized | Aliases |
|---|---|
| `list_price` | `ListPrice` |
| `close_price` | `ClosePrice` |
| `year_built` | `YearBuilt` |
| `listing_contract_date` | `ListingContractDate` (kept in `extra`) |
| `close_date` | `CloseDate` (kept in `extra`) |
| `modification_timestamp` | `ModificationTimestamp` (kept in `extra`) |

## Building and location

| Normalized | Aliases |
|---|---|
| `subdivision` | `SubdivisionName`, `Subdivision` |
| `building_name` | `BuildingName`, `Building` |
| `latitude` / `longitude` | `Latitude` / `Longitude` |
| `county` | `CountyOrParish` (kept in `extra`) |

## Media

`Media`, `Photos`, or `Images`; each item may be a URL string or an object using
`MediaURL` / `Url` / `URL` / `src`, `MediaOrder` / `Order` / `Position`, `MediaKey`,
`ShortDescription`, `ImageWidth`, `ImageHeight`. Photos are sorted by order.

`Media` is **not** trusted as a count: in the pilot, records with `PhotosCount: 58`
held one stored object, and records with `PhotosCount: 1` held fifty-five. Always
enumerate the actual gallery.

## What is deliberately not read

- agent and office contact details (privacy; not needed for either stage);
- private remarks;
- financial fields beyond list/close price;
- anything that would end up in a public artefact.

The whole source record is **not** copied into `Listing.raw` by default, because it
contains exactly the fields above. `listing-intel reso --include-raw` keeps it for a
local debug run; the flag is off in every other path, and `to_dict()` then serialises an
empty object. `ListOfficeName` is not read at all.
