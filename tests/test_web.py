from __future__ import annotations

import gzip
import io

import pytest

from listing_intel import web
from listing_intel.web import (
    MAX_HTML_BYTES,
    ensure_http_url,
    extract_text,
    fetch,
    gunzip_limited,
    jsonld_nodes,
    page_images,
    parse_html,
    read_limited,
)

HTML = """
<!doctype html><html><head>
<title>7600 Bayline Dr 1206 - Condominium for sale | $985,000</title>
<meta property="og:title" content="7600 Bayline Dr 1206 | $985,000">
<meta property="og:description" content="Bright corner residence with a terrace.">
<meta property="og:image" content="https://cdn.example/images/777/777-1.jpg">
<script type="application/ld+json">
{"@context":"https://schema.org","@graph":[
 {"@type":["Place","Apartment"],
  "name":"7600 Bayline Dr 1206",
  "description":"Bright corner residence.",
  "numberOfBedrooms":2,
  "numberOfBathroomsTotal":2,
  "floorSize":{"@type":"QuantitativeValue","value":1245,"unitCode":"FTK"},
  "address":{"@type":"PostalAddress","streetAddress":"7600 Bayline Dr #1206",
             "addressLocality":"Bayline","addressRegion":"FL","postalCode":"33000"},
  "geo":{"latitude":25.85,"longitude":-80.12},
  "image":["https://cdn.example/images/777/777-1.jpg","https://cdn.example/images/777/777-2.jpg"]},
 {"@type":"Offer","price":985000,"priceCurrency":"USD"}
]}
</script></head>
<body>
<h1>7600 Bayline Dr 1206</h1>
<p>Bright corner residence with floor to ceiling glass.</p>
<img src="/logo.png" alt="logo">
<img data-src="https://cdn.example/images/777/777-3.jpg">
<img srcset="https://cdn.example/images/777/777-4.jpg 1x, https://cdn.example/images/777/777-4@2x.jpg 2x">
<script>var tracking = "not text";</script>
</body></html>
"""


def test_jsonld_is_flattened() -> None:
    nodes = jsonld_nodes(HTML)
    types = {
        item
        for node in nodes
        for item in (node.get("@type") if isinstance(node.get("@type"), list) else [node.get("@type")])
    }
    assert "Place" in types
    assert "Offer" in types


def test_listing_from_jsonld() -> None:
    page = parse_html(HTML, "https://example.com/listing")
    listing = page.listing
    assert listing.beds == 2
    assert listing.baths_total == 2
    assert listing.living_area_sf == 1245
    assert listing.list_price == 985000
    assert listing.address.unit == "1206"
    assert listing.address.city == "Bayline"


def test_images_are_deduped_and_filtered() -> None:
    page = parse_html(HTML, "https://example.com/listing")
    urls = page.images
    assert "https://cdn.example/images/777/777-1.jpg" in urls
    assert "https://cdn.example/images/777/777-3.jpg" in urls
    assert "https://cdn.example/images/777/777-4.jpg" in urls
    assert all("logo" not in url for url in urls)
    assert len(urls) == len(set(urls))


def test_image_order_prefers_gallery_numbers() -> None:
    html = '<img src="https://x/9.jpg"><img src="https://x/2.jpg">'
    assert page_images(html, "https://x") == ["https://x/2.jpg", "https://x/9.jpg"]


def test_text_skips_scripts() -> None:
    text = extract_text(HTML)
    assert "Bright corner residence" in text
    assert "tracking" not in text


def test_page_roundtrip_dict() -> None:
    page = parse_html(HTML, "https://example.com/listing")
    payload = page.to_dict()
    assert payload["listing"]["address"]["unit"] == "1206"


# --------------------------------------------------------------------- address


def test_unit_inside_street_address() -> None:
    # Portal pages often put the unit at the end of streetAddress instead of a
    # dedicated field: "7000 Bayline Dr 1206".
    html = """<html><head><title>7000 Bayline Dr 1206, Bayline</title>
    <script type="application/ld+json">
    {"@type":["Place","Apartment"],"name":"7000 Bayline Dr 1206",
     "address":{"streetAddress":"7000 Bayline Dr 1206","addressLocality":"Bayline"}}
    </script></head><body></body></html>"""
    listing = parse_html(html, "https://example.com/p").listing
    assert listing.address.unit == "1206"
    assert listing.address.line1 == "7000 Bayline Dr"
    assert listing.unit_number == "1206"


def test_five_digit_zip_is_not_a_unit() -> None:
    html = """<html><head>
    <script type="application/ld+json">
    {"@type":["Place","Apartment"],"name":"7600 Bayline Dr",
     "address":{"streetAddress":"7600 Bayline Dr 33000","addressLocality":"Bayline"}}
    </script></head><body></body></html>"""
    listing = parse_html(html, "https://example.com/p").listing
    assert listing.address.unit == ""
    assert "33000" in listing.address.line1


# --------------------------------------------------------------------- jsonld gaps


def test_description_without_a_name_is_kept() -> None:
    html = """<html><head><script type="application/ld+json">
    {"@type":["Place","Apartment"],"description":"Quiet corner unit with a terrace.",
     "address":{"streetAddress":"7600 Bayline Dr","addressLocality":"Bayline"}}
    </script></head><body></body></html>"""
    listing = parse_html(html, "https://example.com/p").listing
    assert listing.public_remarks == "Quiet corner unit with a terrace."


def test_metric_floor_size_goes_to_square_metres() -> None:
    html = """<html><head><script type="application/ld+json">
    {"@type":["Place","Apartment"],"name":"7600 Bayline Dr",
     "floorSize":{"@type":"QuantitativeValue","value":115.7,"unitCode":"MTK"}}
    </script></head><body></body></html>"""
    listing = parse_html(html, "https://example.com/p").listing
    assert listing.living_area_m2_value == 115.7
    assert listing.living_area_sf is None


def test_price_is_not_taken_from_scripts() -> None:
    html = """<html><body><h1>Bayline residence</h1>
    <script>var price_floor = "$1,200,000";</script>
    </body></html>"""
    listing = parse_html(html, "https://example.com/p").listing
    assert listing.list_price is None


def test_price_falls_back_to_visible_text() -> None:
    html = """<html><body><h1>Bayline residence</h1><p>Asking $985,000 today.</p></body></html>"""
    listing = parse_html(html, "https://example.com/p").listing
    assert listing.list_price == 985000


def test_relative_og_image_is_resolved_and_filtered() -> None:
    html = """<html><head><meta property="og:image" content="/logo.png">
    <meta property="og:title" content="Bayline"></head><body></body></html>"""
    page = parse_html(html, "https://example.com/listing")
    assert page.images == []


# --------------------------------------------------------------------- transport


def test_non_http_schemes_are_refused() -> None:
    for url in ("file:///C:/Windows/win.ini", "ftp://example.com/x", "data:text/html,hi"):
        with pytest.raises(ValueError, match="only http"):
            ensure_http_url(url)
        with pytest.raises(ValueError, match="only http"):
            fetch(url)


def test_oversized_body_is_refused() -> None:
    class FakeResponse:
        def read(self, size: int = -1) -> bytes:
            return b"x" * (MAX_HTML_BYTES + 2)

    with pytest.raises(ValueError, match="larger than"):
        read_limited(FakeResponse(), MAX_HTML_BYTES)


def test_gzip_bomb_is_refused() -> None:
    bomb = gzip.compress(b"0" * (MAX_HTML_BYTES + 1024))
    with pytest.raises(ValueError, match="expands beyond"):
        gunzip_limited(bomb, MAX_HTML_BYTES)


def test_gzip_within_limit_is_read() -> None:
    payload = gzip.compress(b"<html>ok</html>")
    assert gunzip_limited(payload, MAX_HTML_BYTES) == b"<html>ok</html>"


def test_redirect_into_file_scheme_is_refused() -> None:
    handler = web._SchemeGuardedRedirect()
    with pytest.raises(ValueError, match="only http"):
        handler.redirect_request(
            None, io.BytesIO(), 302, "Found", {}, "file:///C:/Windows/win.ini"
        )
