"""Cheap "is this photo a floor plan?" prefilter.

No ML: floor plans are bright, almost colourless, and line-dense. The score is
only a triage hint - the final decision belongs to the vision model or a human.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class ImageScore:
    path: str
    width: int
    height: int
    white_fraction: float
    edge_fraction: float
    colourfulness: float
    score: float

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "width": self.width,
            "height": self.height,
            "white_fraction": round(self.white_fraction, 3),
            "edge_fraction": round(self.edge_fraction, 3),
            "colourfulness": round(self.colourfulness, 1),
            "score": round(self.score, 3),
        }


def _require_pillow():
    try:
        from PIL import Image, ImageFilter
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise RuntimeError("image scoring needs pillow: pip install listing-intel[images]") from error
    return Image, ImageFilter


def score_image(path: str | Path) -> ImageScore:
    Image, ImageFilter = _require_pillow()
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        rgb.thumbnail((240, 240))
        width, height = rgb.size
        pixels = rgb.tobytes()

        white = 0
        colour = 0.0
        for index in range(0, len(pixels), 3):
            red, green, blue = pixels[index], pixels[index + 1], pixels[index + 2]
            high, low = max(red, green, blue), min(red, green, blue)
            if low >= 200 and high - low <= 20:
                white += 1
            colour += high - low
        total = max(len(pixels) // 3, 1)
        white_fraction = white / total
        colourfulness = colour / total

        edges = rgb.convert("L").filter(ImageFilter.FIND_EDGES)
        edge_pixels = sum(1 for value in edges.tobytes() if value > 40)
        edge_fraction = edge_pixels / total

    score = (
        0.50 * white_fraction
        + 0.35 * min(edge_fraction / 0.08, 1.0)
        + 0.15 * (1.0 - min(colourfulness / 30.0, 1.0))
    )
    return ImageScore(
        path=str(path),
        width=width,
        height=height,
        white_fraction=white_fraction,
        edge_fraction=edge_fraction,
        colourfulness=colourfulness,
        score=score,
    )


def rank_images(paths: Iterable[str | Path]) -> list[ImageScore]:
    """Score every readable image, best first.

    A missing dependency is not an unreadable file: ``RuntimeError`` is raised
    before the loop so ``detect`` fails loudly instead of printing an empty list
    and exiting 0 as if every photo had been checked.
    """
    _require_pillow()
    scores = []
    for path in paths:
        try:
            scores.append(score_image(path))
        except OSError:
            continue
    scores.sort(key=lambda item: item.score, reverse=True)
    return scores
