"""Generic page source: any listing URL -> :class:`Listing` + page text.

Order of evidence:

1. schema.org JSON-LD (``RealEstateListing``, ``Place``/``Apartment``, ``Offer``);
2. Open Graph tags;
3. plain ``<img>`` gallery links.

The result is only as good as the markup, so every field is optional and
``listing.extra["evidence"]`` records which layer supplied what.
"""

from __future__ import annotations

import gzip
import json
import re
import urllib.error
import urllib.request
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, ClassVar
from urllib.parse import urljoin, urlparse

from .models import Address, Listing, Photo

USER_AGENT = (
    "listing-intel/0.1 (+https://github.com/azraeldk/listing-intel) "
    "python-urllib"
)
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".avif")
ALLOWED_SCHEMES = ("http", "https")
#: Hard cap on one HTML page; a listing page is far smaller, and the cap stops a
#: hostile or broken server from filling memory.
MAX_HTML_BYTES = 10 * 1024 * 1024
#: Hard cap on one downloaded image.
MAX_IMAGE_BYTES = 25 * 1024 * 1024
SKIP_IMAGE_TOKENS = (
    "logo", "icon", "favicon", "sprite", "avatar", "placeholder", "pixel",
    "spinner", "loader", "badge", "flag", "arrow", "star", "payment", "social",
    "emoji", "close", "search", "menu", "chevron", "play", "video-icon",
)
_IMG_TAG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_ATTR = re.compile(r"([\w:-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.IGNORECASE)
_JSONLD = re.compile(
    r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)
_META = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_PRICE = re.compile(r"\$\s?([\d,]{4,})")
_UNIT = re.compile(
    r"(?:#|\bUnit\b|\bApt\b|\bSuite\b)\s*[-:#]?\s*([A-Z0-9][A-Z0-9-]{0,7})\b",
    re.IGNORECASE,
)


@dataclass
class WebPage:
    url: str
    title: str = ""
    description: str = ""
    text: str = ""
    listing: Listing = field(default_factory=Listing)
    images: list[str] = field(default_factory=list)
    jsonld: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "description": self.description,
            "text": self.text,
            "images": self.images,
            "listing": self.listing.to_dict(),
        }


def ensure_http_url(url: str) -> None:
    """Reject anything that is not http(s): ``file://``, ``ftp://``, ``data:``."""
    scheme = urlparse(url).scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise ValueError(
            f"only http(s) URLs are supported, got {scheme + ':' if scheme else 'no scheme'}"
        )


class _SchemeGuardedRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only into http(s), so a 302 cannot reach the filesystem."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        ensure_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def read_limited(response, limit: int, what: str = "response") -> bytes:  # type: ignore[no-untyped-def]
    data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{what} is larger than the {limit} byte limit")
    return data


def gunzip_limited(payload: bytes, limit: int, what: str = "response") -> bytes:
    """Decompress with a ceiling: a gzip bomb must not expand into memory."""
    import io

    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{what} expands beyond the {limit} byte limit")
    return data


def fetch(url: str, timeout: float = 25.0, headers: dict[str, str] | None = None) -> str:
    ensure_http_url(url)
    request_headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    opener = urllib.request.build_opener(_SchemeGuardedRedirect)
    with opener.open(request, timeout=timeout) as response:
        ensure_http_url(response.geturl() or url)
        payload = read_limited(response, MAX_HTML_BYTES, "page")
        if response.headers.get("Content-Encoding", "").lower() == "gzip":
            payload = gunzip_limited(payload, MAX_HTML_BYTES, "page")
        charset = response.headers.get_content_charset() or "utf-8"
    return payload.decode(charset, errors="replace")


# --------------------------------------------------------------------------- text


class _TextExtractor(HTMLParser):
    _SKIP: ClassVar[set[str]] = {"script", "style", "noscript", "svg", "template", "iframe"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "tr", "section"}:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag in {"p", "div", "li", "h1", "h2", "h3", "h4", "tr"}:
            self.chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth and data.strip():
            self.chunks.append(data.strip())


def extract_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    lines: list[str] = []
    seen: set[str] = set()
    for line in "".join(parser.chunks).splitlines():
        cleaned = re.sub(r"\s+", " ", line).strip()
        if len(cleaned) < 3 or cleaned in seen:
            continue
        seen.add(cleaned)
        lines.append(cleaned)
    return "\n".join(lines)


# --------------------------------------------------------------------------- JSON-LD


def _iter_nodes(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for key in ("@graph", "mainEntity", "itemOffered", "about"):
            if key in value:
                yield from _iter_nodes(value[key])
    elif isinstance(value, list):
        for item in value:
            yield from _iter_nodes(item)


def jsonld_nodes(html: str) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    for block in _JSONLD.findall(html):
        raw = block.strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        nodes.extend(_iter_nodes(payload))
    return nodes


def _types(node: dict[str, Any]) -> set[str]:
    value = node.get("@type", [])
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {str(item) for item in value}
    return set()


def _quantitative(value: Any) -> float | None:
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


_METRIC_UNITS = {"mtk", "m2", "sqm", "sqmtr", "squaremeter", "squaremeters"}


def _is_metric_unit(value: Any) -> bool:
    """True when a schema.org QuantitativeValue is expressed in metres squared."""
    if not isinstance(value, dict):
        return False
    code = str(value.get("unitCode") or value.get("unitText") or "").strip().lower()
    return code in _METRIC_UNITS or "meter" in code or code in {"m²", "m^2"}


def _parse_street_address(street: str) -> tuple[str, str, str]:
    """Split ``7000 Bayline Dr 1206`` into number, street, unit."""
    tokens = street.replace(",", " ").split()
    if not tokens:
        return "", "", ""
    number = tokens[0] if tokens[0][:1].isdigit() else ""
    rest = tokens[1:] if number else tokens[:]
    unit = ""
    match = _UNIT.search(street)
    if match:
        unit = match.group(1)
        rest = [token for token in rest if token.upper() != unit.upper()]
        if rest and rest[-1].upper() in {"UNIT", "APT", "SUITE", "STE", "#"}:
            rest.pop()
    elif len(rest) >= 3:
        candidate = rest[-1]
        # A five-digit token in an address is a ZIP code, not a unit number.
        is_zip = len(candidate) == 5 and candidate.isdigit()
        if not is_zip and len(candidate) <= 5 and any(character.isdigit() for character in candidate):
            unit = candidate
            rest = rest[:-1]
    return number, " ".join(rest), unit


def _jsonld_listing(nodes: Sequence[dict[str, Any]], url: str) -> tuple[Listing, list[str], dict[str, Any]]:
    evidence: dict[str, Any] = {}
    listing = Listing(source="web", source_url=url)
    images: list[str] = []

    place = next(
        (n for n in nodes if _types(n) & {"Place", "Apartment", "Accommodation", "SingleFamilyResidence", "House"}),
        None,
    )
    offer = next((n for n in nodes if "Offer" in _types(n)), None)
    listing_node = next((n for n in nodes if "RealEstateListing" in _types(n)), None)

    if place:
        evidence["place"] = True
        name = str(place.get("name") or "")
        description = str(place.get("description") or "")
        if description:
            listing.public_remarks = description
        if name:
            listing.extra["headline"] = name
        listing.beds = _quantitative(place.get("numberOfBedrooms"))
        listing.baths_total = _quantitative(place.get("numberOfBathroomsTotal"))
        floor_size = place.get("floorSize")
        size = _quantitative(floor_size)
        if size:
            if _is_metric_unit(floor_size):
                listing.living_area_m2_value = size
            else:
                listing.living_area_sf = size
        address = place.get("address") or {}
        if isinstance(address, dict):
            street = str(address.get("streetAddress") or "")
            number, street_name, unit = _parse_street_address(street)
            listing.address = Address(
                street_number=number,
                street_name=street_name,
                unit=unit,
                city=str(address.get("addressLocality") or ""),
                state=str(address.get("addressRegion") or ""),
                postal_code=str(address.get("postalCode") or ""),
                country=str(address.get("addressCountry") or "US"),
            )
            listing.unit = unit
        geo = place.get("geo") or {}
        if isinstance(geo, dict):
            listing.latitude = _quantitative(geo.get("latitude"))
            listing.longitude = _quantitative(geo.get("longitude"))
        for item in _as_list(place.get("image")):
            image_url = item.get("url") if isinstance(item, dict) else item
            if image_url:
                images.append(str(image_url))

    if listing_node:
        evidence["listing"] = True
        for item in _as_list(listing_node.get("image")):
            image_url = item.get("url") if isinstance(item, dict) else item
            if image_url:
                images.append(str(image_url))
        if not listing.public_remarks:
            listing.public_remarks = str(listing_node.get("description") or "")

    if offer:
        evidence["offer"] = True
        price = _quantitative(offer.get("price"))
        if price:
            listing.list_price = price

    return listing, _dedupe(images), evidence


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


# --------------------------------------------------------------------------- Open Graph


def _meta_tags(html: str) -> dict[str, str]:
    tags: dict[str, str] = {}
    for tag in _META.findall(html):
        attrs = {m.group(1).lower(): (m.group(2) or m.group(3) or "") for m in _ATTR.finditer(tag)}
        key = attrs.get("property") or attrs.get("name")
        content = attrs.get("content")
        if key and content:
            tags.setdefault(key.lower(), content.strip())
    return tags


# --------------------------------------------------------------------------- images


def _dedupe(urls: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for url in urls:
        if not url:
            continue
        key = url.split("?")[0].split("#")[0]
        if key in seen:
            continue
        seen.add(key)
        result.append(url)
    return result


def _looks_like_photo(url: str) -> bool:
    path = urlparse(url).path.lower()
    if not path.endswith(IMAGE_EXTENSIONS):
        return False
    lowered = path.rsplit("/", 1)[-1]
    return not any(token in lowered for token in SKIP_IMAGE_TOKENS)


def _image_order(url: str, fallback: int) -> tuple[int, int]:
    match = re.search(r"[-_/](\d{1,4})\.(?:jpe?g|png|webp|avif)$", url, re.IGNORECASE)
    return (int(match.group(1)) if match else 10_000 + fallback, fallback)


def page_images(html: str, base_url: str) -> list[str]:
    candidates: list[str] = []
    for tag in _IMG_TAG.findall(html):
        attrs = {m.group(1).lower(): (m.group(2) or m.group(3) or "") for m in _ATTR.finditer(tag)}
        for key in ("src", "data-src", "data-lazy-src", "data-original", "data-url"):
            if attrs.get(key):
                candidates.append(urljoin(base_url, attrs[key]))
        if attrs.get("srcset"):
            first = attrs["srcset"].split(",")[0].strip().split(" ")[0]
            if first:
                candidates.append(urljoin(base_url, first))
    for href in re.findall(r"href=[\"']([^\"']+\.(?:jpe?g|png|webp))[\"']", html, re.IGNORECASE):
        candidates.append(urljoin(base_url, href))

    photos = [url for url in _dedupe(candidates) if _looks_like_photo(url)]
    indexed = list(enumerate(photos))
    indexed.sort(key=lambda pair: _image_order(pair[1], pair[0]))
    return [url for _, url in indexed]


# --------------------------------------------------------------------------- public API


def _unit_from_title(title: str, address: Address) -> str:
    """Pick the unit token that follows the street line in a title.

    ``7000 Bayline Dr 1206, Bayline`` -> ``1206`` when the record itself
    has no unit field (common on portal pages).
    """
    line1 = address.line1
    if not line1 or not title.upper().startswith(line1.upper()):
        return ""
    rest = title[len(line1):].lstrip(" ,-")
    token = rest.split(",")[0].strip().split(" ")[0] if rest else ""
    if token and len(token) <= 6 and any(character.isdigit() for character in token):
        return token
    return ""


def parse_html(html: str, url: str) -> WebPage:
    nodes = jsonld_nodes(html)
    listing, jsonld_images, evidence = _jsonld_listing(nodes, url)
    meta = _meta_tags(html)

    title_match = _TITLE.search(html)
    title = meta.get("og:title") or (title_match.group(1).strip() if title_match else "")
    description = meta.get("og:description", "") or meta.get("description", "")

    if not listing.public_remarks:
        listing.public_remarks = description
    if not listing.list_price and meta.get("product:price:amount"):
        try:
            listing.list_price = float(meta["product:price:amount"])
        except ValueError:
            pass
    if not listing.list_price:
        price_match = _PRICE.search(extract_text(html))
        if price_match:
            listing.list_price = float(price_match.group(1).replace(",", ""))
    if not listing.address.unit:
        match = _UNIT.search(title)
        if match:
            listing.address.unit = match.group(1)
        else:
            listing.address.unit = _unit_from_title(title, listing.address)
    listing.unit = listing.address.unit

    og_image = urljoin(url, meta["og:image"]) if meta.get("og:image") else ""
    og_images = [og_image] if og_image and _looks_like_photo(og_image) else []
    images = _dedupe([*jsonld_images, *og_images, *page_images(html, url)])
    listing.photos = [Photo(url=image, order=index + 1) for index, image in enumerate(images)]
    listing.extra["evidence"] = evidence

    text = extract_text(html)
    listing.extra["headline"] = listing.extra.get("headline") or title
    listing.extra["page_text"] = text

    return WebPage(
        url=url,
        title=title,
        description=description,
        text=text,
        listing=listing,
        images=images,
        jsonld=nodes,
    )


def fetch_page(url: str, timeout: float = 25.0) -> WebPage:
    return parse_html(fetch(url, timeout=timeout), url)
