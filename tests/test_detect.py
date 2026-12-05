from __future__ import annotations

from pathlib import Path

import pytest

from listing_intel.detect import rank_images, score_image


def _plan_like(path: Path) -> None:
    PIL = pytest.importorskip("PIL.Image")
    PILDraw = pytest.importorskip("PIL.ImageDraw")
    image = PIL.new("RGB", (400, 300), "white")
    draw = PILDraw.Draw(image)
    for x in range(20, 380, 40):
        draw.line((x, 20, x, 280), fill="black", width=2)
    for y in range(20, 280, 40):
        draw.line((20, y, 380, y), fill="black", width=2)
    image.save(path)


def _photo_like(path: Path) -> None:
    PIL = pytest.importorskip("PIL.Image")
    image = PIL.new("RGB", (400, 300), (120, 90, 60))
    pixels = image.load()
    for x in range(400):
        for y in range(300):
            pixels[x, y] = (x % 255, (x + y) % 255, y % 255)
    image.save(path)


def test_plan_scores_higher_than_photo(tmp_path: Path) -> None:
    plan = tmp_path / "plan.jpg"
    photo = tmp_path / "photo.jpg"
    _plan_like(plan)
    _photo_like(photo)
    assert score_image(plan).score > score_image(photo).score


def test_rank_images_orders_by_score(tmp_path: Path) -> None:
    plan = tmp_path / "plan.jpg"
    photo = tmp_path / "photo.jpg"
    _plan_like(plan)
    _photo_like(photo)
    ranked = rank_images([photo, plan])
    assert Path(ranked[0].path).name == "plan.jpg"


def test_missing_pillow_is_reported_not_swallowed(tmp_path: Path, monkeypatch) -> None:
    import builtins

    from listing_intel import detect

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("PIL"):
            raise ImportError("no pillow here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(RuntimeError, match="needs pillow"):
        detect.rank_images([tmp_path / "whatever.jpg"])


def test_unreadable_file_is_skipped(tmp_path: Path) -> None:
    pytest.importorskip("PIL.Image")
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"not an image")
    assert rank_images([broken]) == []
