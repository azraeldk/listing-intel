from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from listing_intel.cli import main


def test_demo_runs_offline(tmp_path: Path) -> None:
    code = main(["demo", "--out", str(tmp_path)])
    assert code == 0
    assert (tmp_path / "plan.svg").exists()
    assert (tmp_path / "plan.json").exists()
    ET.parse(tmp_path / "plan.svg")


def test_demo_plan_checks_out(tmp_path: Path) -> None:
    assert main(["demo", "--out", str(tmp_path)]) == 0
    payload = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    assert payload["checks"]["ok"]
    assert payload["anchor"]["unit"] == "0806"
    assert payload["solver"]["after_area_error_pct"] <= payload["solver"]["before_area_error_pct"]


def test_reso_command(tmp_path: Path) -> None:
    record = {
        "ListingId": "X1",
        "StandardStatus": "Active",
        "UnparsedAddress": "1 Main St #1206, Bayline, FL 33000",
        "LivingArea": 1245,
    }
    source = tmp_path / "record.json"
    source.write_text(json.dumps({"value": [record]}), encoding="utf-8")
    assert main(["reso", str(source), "--out", str(tmp_path / "out")]) == 0
    listing = json.loads((tmp_path / "out" / "listing.json").read_text(encoding="utf-8"))
    assert listing["listing_id"] == "X1"
    assert listing["living_area_sqft"] == 1245
    assert listing["raw"] == {}


def test_reso_command_keeps_raw_only_on_request(tmp_path: Path) -> None:
    record = {"ListingId": "X1", "UnparsedAddress": "1 Main St, Bayline, FL"}
    source = tmp_path / "record.json"
    source.write_text(json.dumps({"value": [record]}), encoding="utf-8")
    assert main(["reso", str(source), "--out", str(tmp_path / "out"), "--include-raw"]) == 0
    listing = json.loads((tmp_path / "out" / "listing.json").read_text(encoding="utf-8"))
    assert listing["raw"]["ListingId"] == "X1"


def test_photo_suffix_ignores_fragments_and_queries() -> None:
    from listing_intel.cli import _photo_suffix

    assert _photo_suffix("https://cdn.example/a/1.jpg?x=1") == ".jpg"
    assert _photo_suffix("https://cdn.example/a/1.jpg#frag") == ".jpg"
    assert _photo_suffix("https://cdn.example/a/1.php") == ".jpg"
    assert _photo_suffix("https://cdn.example/a/1.WEBP") == ".webp"


def test_download_refuses_non_http_urls(tmp_path: Path, capsys) -> None:
    from listing_intel.cli import _download_photos

    saved = _download_photos(["file:///C:/Windows/win.ini"], tmp_path / "photos")
    assert saved == []
    assert "only http" in capsys.readouterr().err


def test_dry_run_counts_batches(tmp_path: Path, capsys) -> None:
    listing = {
        "listing_id": "X1",
        "address": {"street_number": "1", "street_name": "Main St", "unit": "1206"},
        "public_remarks": "Corner unit.",
    }
    (tmp_path / "listing.json").write_text(json.dumps(listing), encoding="utf-8")
    photos = tmp_path / "photos"
    photos.mkdir()
    for index in range(3):
        (photos / f"{index}.jpg").write_bytes(b"x")
    code = main(
        [
            "enrich",
            "--listing",
            str(tmp_path / "listing.json"),
            "--photos",
            str(photos),
            "--dry-run",
            "--batch-size",
            "2",
        ]
    )
    assert code == 0
    assert "2 batch" in capsys.readouterr().out


def test_missing_optional_dependency_is_a_clean_exit(tmp_path: Path, monkeypatch, capsys) -> None:
    """`detect` without pillow must print one line and exit non-zero, not traceback."""
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("PIL"):
            raise ImportError("no pillow here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    (tmp_path / "a.jpg").write_bytes(b"not an image")
    code = main(["detect", "--dir", str(tmp_path)])
    assert code == 2
    assert "pillow" in capsys.readouterr().err
