"""Command line interface.

    listing-intel web https://example.com/listing/123 --out out/123
    listing-intel reso record.json --out out/record
    listing-intel detect --dir photos/
    listing-intel enrich --listing out/123/listing.json --photos photos/
    listing-intel plan --listing out/123/listing.json --library anchors.json --out out/123
    listing-intel demo --out demo-out
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlparse

from . import __version__
from .anchor import AnchorLibrary
from .detect import rank_images
from .enrich import enrich, render_markdown
from .models import Listing
from .planner import NoAnchorError, build_plan
from .prompts import PHOTO_FACTS_BATCH
from .reso import listings_from_reso
from .svg import save as save_svg
from .vision import (
    PROVIDERS,
    TOKENS_PER_IMAGE,
    VisionClient,
    api_key_from_env,
    estimate_tokens,
)
from .web import IMAGE_EXTENSIONS, fetch_page


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_listing(path: str | Path) -> Listing:
    return Listing.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def _photo_suffix(url: str) -> str:
    """Extension from the URL path only: a ``#fragment`` must not become one."""
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix if suffix in IMAGE_EXTENSIONS else ".jpg"


def _download_photos(
    urls: Sequence[str],
    target: Path,
    limit: int | None = None,
    pause: float = 0.0,
) -> list[Path]:
    import urllib.request

    from .web import MAX_IMAGE_BYTES, USER_AGENT, ensure_http_url, read_limited

    target.mkdir(parents=True, exist_ok=True)
    selected = urls if limit is None else urls[:limit]
    saved: list[Path] = []
    for index, url in enumerate(selected, start=1):
        try:
            ensure_http_url(url)
        except ValueError as error:
            print(f"  ! photo {index}: {error}", file=sys.stderr)
            continue
        path = target / f"{index:02d}{_photo_suffix(url)}"
        if path.exists():
            saved.append(path)
            continue
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                path.write_bytes(read_limited(response, MAX_IMAGE_BYTES, f"photo {index}"))
        except (OSError, ValueError) as error:
            print(f"  ! photo {index}: {error}", file=sys.stderr)
            continue
        saved.append(path)
        if pause:
            time.sleep(pause)
    return saved


def cmd_web(args: argparse.Namespace) -> int:
    page = fetch_page(args.url)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    _write_json(out / "listing.json", page.listing.to_dict())
    (out / "page_text.txt").write_text(page.text, encoding="utf-8")
    print(f"{page.listing.title or page.url}")
    print(f"  photos: {len(page.listing.photos)}  price: {page.listing.list_price}")
    print(f"  area: {page.listing.living_area_sqft} SF  beds: {page.listing.beds}  unit: {page.listing.unit_number or '-'}")
    print(f"  written: {out / 'listing.json'}")
    if args.download:
        saved = _download_photos(
            [photo.url for photo in page.listing.photos],
            out / "photos",
            args.max_photos,
            pause=args.pause,
        )
        print(f"  downloaded: {len(saved)} -> {out / 'photos'}")
    return 0


def cmd_reso(args: argparse.Namespace) -> int:
    payload = json.loads(Path(args.file).read_text(encoding="utf-8"))
    listings = listings_from_reso(payload, include_raw=args.include_raw)
    if not listings:
        print("no records in payload", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    _write_json(out / "listing.json", listings[0].to_dict())
    if len(listings) > 1:
        _write_json(out / "listings.json", [listing.to_dict() for listing in listings])
    listing = listings[0]
    print(f"{listing.title}")
    print(f"  records: {len(listings)}  photos: {len(listing.photos)}  area: {listing.living_area_sqft} SF")
    print(f"  written: {out / 'listing.json'}")
    return 0


def cmd_detect(args: argparse.Namespace) -> int:
    directory = Path(args.dir)
    extensions = {".jpg", ".jpeg", ".png", ".webp"}
    paths = sorted(p for p in directory.iterdir() if p.suffix.lower() in extensions)
    scores = rank_images(paths)
    for score in scores[: args.top]:
        print(f"{score.score:.3f}  {score.white_fraction:.2f} white  {Path(score.path).name}")
    if args.out:
        import csv

        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(scores[0].to_dict()) if scores else ["path"])
            writer.writeheader()
            for score in scores:
                writer.writerow(score.to_dict())
        print(f"written: {target}")
    return 0


def cmd_enrich(args: argparse.Namespace) -> int:
    listing = _load_listing(args.listing)
    photo_dir = Path(args.photos)
    photos = sorted(
        p for p in photo_dir.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
    )
    if not photos:
        print(f"no photos in {photo_dir}", file=sys.stderr)
        return 2
    if args.max_images is not None:
        photos = photos[: args.max_images]

    if args.dry_run:
        batches = (len(photos) + args.batch_size - 1) // args.batch_size
        # The prompt text (system + anchor excerpt) is resent with every batch.
        per_batch_text = estimate_tokens(listing.anchor_text()[:6000] + PHOTO_FACTS_BATCH, 0)
        estimate = batches * per_batch_text + len(photos) * TOKENS_PER_IMAGE
        print(
            f"dry run: {len(photos)} photos, {batches} batch(es), "
            f"~{estimate} input tokens (upper bound)"
        )
        return 0

    client = VisionClient.for_provider(
        args.provider,
        api_key=args.api_key or api_key_from_env(args.provider),
        pause=args.pause,
        cache_dir=args.cache,
        **({"model": args.model} if args.model else {}),
        **({"base_url": args.base_url} if args.base_url else {}),
    )
    result = enrich(client, listing, photos, batch_size=args.batch_size, max_images=args.max_images)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    result.save(out / "facts.json")
    (out / "facts.md").write_text(render_markdown(listing, result), encoding="utf-8")
    print(f"facts: {len(result.facts)}  dropped: {result.dropped_as_known}  merged: {result.merged}")
    print(f"tokens: {result.usage.total_tokens} (estimated: {result.usage.estimated})")
    print(f"written: {out / 'facts.md'}")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    listing = _load_listing(args.listing)
    library = AnchorLibrary.load(args.library)
    target = None if args.target_area in (None, "auto") else float(args.target_area)
    room_targets = None
    if args.room_targets:
        room_targets = {
            str(key): float(value)
            for key, value in json.loads(Path(args.room_targets).read_text(encoding="utf-8")).items()
        }
    try:
        result = build_plan(
            listing, library, target_m2=target, room_targets=room_targets, min_score=args.min_score
        )
    except NoAnchorError as error:
        print(str(error), file=sys.stderr)
        for candidate in error.candidates:
            print(f"  closest: {candidate.entry.unit} ({candidate.score:.2f})", file=sys.stderr)
        return 2

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    _write_json(out / "plan.json", result.to_dict())
    title = f"Unit {listing.unit_number} - {listing.address.line1}".strip(" -")
    subtitle = (
        f"anchor {result.anchor.entry.unit} ({result.anchor.score:.2f}) - "
        f"{result.target_m2:.1f} m\u00b2 living \u00b7 schematic"
    )
    save_svg(result.topology, out / "plan.svg", title=title, subtitle=subtitle)
    print(f"unit {listing.unit_number}: {result.target_m2:.1f} m2, {len(result.topology.rooms)} rooms")
    print(f"  anchor: {result.anchor.entry.unit} score {result.anchor.score:.2f}")
    if result.solve:
        print(f"  solver: {result.solve.before_area_error_pct:.1f}% -> {result.solve.after_area_error_pct:.1f}%")
    print(f"  checks: {'ok' if result.checks['ok'] else result.checks['issues']}")
    print(f"  written: {out / 'plan.svg'}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from importlib.resources import as_file, files

    # ``as_file`` works both from a source tree and from an installed wheel,
    # where the package data has no real directory to point at.
    with as_file(files("listing_intel") / "examples") as examples_dir:
        examples = Path(examples_dir)
        library = AnchorLibrary.load(examples / "anchor-library.json")
        listing = Listing.from_dict(
            json.loads((examples / "listing.json").read_text(encoding="utf-8"))
        )
        room_targets = None
        targets_file = examples / "room-targets.json"
        if targets_file.exists():
            room_targets = {
                str(key): float(value)
                for key, value in json.loads(targets_file.read_text(encoding="utf-8")).items()
            }
    result = build_plan(listing, library, room_targets=room_targets)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    _write_json(out / "plan.json", result.to_dict())
    save_svg(
        result.topology,
        out / "plan.svg",
        title=f"Unit {listing.unit_number} - {listing.address.line1}",
        subtitle=(
            f"anchor {result.anchor.entry.unit} ({result.anchor.score:.2f}) - "
            f"{result.target_m2:.1f} m\u00b2 living \u00b7 offline demo"
        ),
    )
    print(f"anchor: {result.anchor.entry.unit} score {result.anchor.score:.2f}")
    print(f"rooms: {len(result.topology.rooms)}  area: {result.target_m2:.1f} m2")
    if result.solve:
        print(f"solver: room area error {result.solve.before_area_error_pct:.1f}% -> {result.solve.after_area_error_pct:.1f}%")
    print(f"checks: {'ok' if result.checks['ok'] else result.checks['issues']}")
    print(f"written: {out / 'plan.svg'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="listing-intel", description=__doc__)
    parser.add_argument("--version", action="version", version=f"listing-intel {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    web = sub.add_parser("web", help="fetch a listing page and extract a listing")
    web.add_argument("url")
    web.add_argument("--out", default="out/web")
    web.add_argument("--download", action="store_true", help="download gallery photos")
    web.add_argument("--max-photos", type=int, default=None)
    web.add_argument("--pause", type=float, default=0.0, help="seconds between photo downloads")
    web.set_defaults(func=cmd_web)

    reso = sub.add_parser("reso", help="read a RESO JSON payload")
    reso.add_argument("file")
    reso.add_argument("--out", default="out/reso")
    reso.add_argument(
        "--include-raw",
        action="store_true",
        help="keep the whole source record in listing.json (debug only: it carries "
        "agent contacts and private remarks)",
    )
    reso.set_defaults(func=cmd_reso)

    detect = sub.add_parser("detect", help="rank images by how much they look like a floor plan")
    detect.add_argument("--dir", required=True)
    detect.add_argument("--out", default=None)
    detect.add_argument("--top", type=int, default=10)
    detect.set_defaults(func=cmd_detect)

    enrich = sub.add_parser("enrich", help="extract facts from photos")
    enrich.add_argument("--listing", required=True)
    enrich.add_argument("--photos", required=True)
    enrich.add_argument("--out", default="out/enrich")
    enrich.add_argument("--model", default=None)
    enrich.add_argument("--base-url", default=None)
    enrich.add_argument(
        "--provider",
        default="zai",
        choices=sorted(PROVIDERS),
        help="hosting preset: zai (default) or nvidia",
    )
    enrich.add_argument(
        "--api-key",
        default=None,
        help="prefer the provider key variable: a key passed here is visible in the "
        "process list and in shell history",
    )
    enrich.add_argument("--batch-size", type=int, default=4)
    enrich.add_argument("--max-images", type=int, default=None)
    enrich.add_argument("--pause", type=float, default=0.0)
    enrich.add_argument("--cache", default=None)
    enrich.add_argument("--dry-run", action="store_true")
    enrich.set_defaults(func=cmd_enrich)

    plan = sub.add_parser("plan", help="build a floor plan from an anchor")
    plan.add_argument("--listing", required=True)
    plan.add_argument("--library", required=True)
    plan.add_argument("--out", default="out/plan")
    plan.add_argument("--target-area", default="auto", help="living area in m2, or 'auto'")
    plan.add_argument("--room-targets", default=None, help="JSON object {room_id: m2}")
    plan.add_argument("--min-score", type=float, default=0.55)
    plan.set_defaults(func=cmd_plan)

    demo = sub.add_parser("demo", help="offline end-to-end demo, no network, no API key")
    demo.add_argument("--out", default="demo-out")
    demo.set_defaults(func=cmd_demo)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except NoAnchorError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except RuntimeError as error:
        # A missing optional dependency (`detect` without pillow) is a user-facing
        # condition, not a crash: say what to install and exit non-zero.
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
