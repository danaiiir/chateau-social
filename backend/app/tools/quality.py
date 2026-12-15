"""Tool 1 — objective photo quality checks with OpenCV (no LLM, no cost).

Checks: valid image file, file size, resolution, sharpness, exposure, near-duplicates.
Only photos that pass go on to the (rate-limited) Gemini vision step.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from ..config import settings
from ..models import QualityReport

try:  # iPhone HEIC support, optional
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover
    pass

ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
ANALYSIS_LONG_SIDE = 1024   # every photo is analysed at the same scale, so scores are comparable
GRID = 4                    # sharpness is measured on a 4x4 grid of regions
TOP_REGIONS = 2             # ...and we keep the 2 sharpest (the subject), not the whole image


# ------------------------------------------------------------------ helpers
def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_image(path: Path, long_side: int = ANALYSIS_LONG_SIDE) -> tuple[np.ndarray, int, int]:
    """Open with Pillow (validates the file, applies EXIF rotation, handles HEIC).
    Returns (BGR uint8 image resized to `long_side`, original width, original height)."""
    with Image.open(path) as im:
        im.verify()                         # raises on truncated / fake files
    with Image.open(path) as im:
        width, height = im.size
        if im.format == "JPEG":
            im.draft("RGB", (long_side * 2, long_side * 2))   # fast JPEG downscale on decode
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((long_side, long_side), Image.Resampling.LANCZOS)
        arr = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    return arr, width, height


def region_sharpness(gray: np.ndarray) -> float:
    """Variance of the Laplacian per region; mean of the sharpest regions.
    Whole-image sharpness wrongly rejects photos with an intentionally blurred background."""
    h, w = gray.shape
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    scores = []
    for i in range(GRID):
        for j in range(GRID):
            tile = lap[i * h // GRID:(i + 1) * h // GRID, j * w // GRID:(j + 1) * w // GRID]
            scores.append(float(tile.var()))
    scores.sort(reverse=True)
    return float(np.mean(scores[:TOP_REGIONS]))


def dhash(gray: np.ndarray) -> str:
    """64-bit difference hash: near-identical images get near-identical hashes."""
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


# ------------------------------------------------------------------ main checks
def analyze_file(path: Path, photo_id: str) -> QualityReport:
    rep = QualityReport(photo_id=photo_id, filename=path.name)

    if path.suffix.lower() not in ALLOWED_EXT:
        rep.valid = False
        rep.issues.append(f"unsupported file type '{path.suffix}'")
        return rep
    size_mb = path.stat().st_size / 1_048_576
    if size_mb > settings.max_file_mb:
        rep.valid = False
        rep.issues.append(f"file too large ({size_mb:.1f} MB > {settings.max_file_mb:g} MB)")
        return rep

    rep.sha256 = sha256_of(path)
    try:
        img, rep.width, rep.height = load_image(path)
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        rep.valid = False
        rep.issues.append(f"not a valid image ({type(exc).__name__})")
        return rep

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    rep.sharpness = round(region_sharpness(gray), 1)
    rep.brightness = round(float(gray.mean()), 1)
    rep.dark_pct = round(float((gray <= 10).mean() * 100), 1)
    rep.bright_pct = round(float((gray >= 250).mean() * 100), 1)
    rep.dhash = dhash(gray)

    # --- rules -------------------------------------------------------------
    short_side = min(rep.width, rep.height)
    if short_side < settings.min_short_side:
        rep.issues.append(f"low resolution ({rep.width}x{rep.height}, need {settings.min_short_side}px short side)")
    if rep.sharpness < settings.min_sharpness:
        rep.issues.append(f"blurry / out of focus (sharpness {rep.sharpness:.0f} < {settings.min_sharpness:.0f})")
    # Fine dining is often dark and moody (low-key). Only reject photos that are dark overall
    # AND have no well-lit subject: p95 = brightness of the brightest 5% of pixels.
    p95 = float(np.percentile(gray, 95))
    if rep.brightness < 40 and rep.dark_pct > 30 and p95 < 160:
        rep.issues.append(f"too dark (brightness {rep.brightness:.0f}, {rep.dark_pct:.0f}% black)")
    if rep.bright_pct > 20:
        rep.issues.append(f"overexposed ({rep.bright_pct:.0f}% blown highlights)")

    rep.quality_score = round(score(rep), 1)
    rep.passed = not rep.issues
    return rep


def score(rep: QualityReport) -> float:
    """0-100. Sharpness 50%, exposure 30%, resolution 20%."""
    # sharpness: log scale, threshold -> 50 points... ~4x threshold -> 100
    s = math.log(max(rep.sharpness, 1) / settings.min_sharpness, 4) * 50 + 50
    sharp_pts = min(max(s, 0), 100)
    # exposure: Chateau's brand is dark and moody, so low-key photos (mean 40+) are NOT penalised.
    # Only very dark, very bright or clipped photos lose points.
    b = rep.brightness
    expo = (100 - max(0, 40 - b) * 2 - max(0, b - 180) * 1.5
            - max(0, rep.dark_pct - 25) * 0.8 - rep.bright_pct * 2)
    expo_pts = min(max(expo, 0), 100)
    res_pts = min(min(rep.width, rep.height) / settings.min_short_side, 1.5) / 1.5 * 100
    return 0.5 * sharp_pts + 0.3 * expo_pts + 0.2 * res_pts


def mark_duplicates(reports: list[QualityReport]) -> None:
    """Exact (same sha256) or near (dHash distance) duplicates: keep the best, flag the rest."""
    valid = sorted((r for r in reports if r.valid and r.dhash), key=lambda r: -r.quality_score)
    kept: list[QualityReport] = []
    for rep in valid:
        original = next(
            (k for k in kept
             if k.sha256 == rep.sha256 or hamming(k.dhash, rep.dhash) <= settings.duplicate_max_distance),
            None,
        )
        if original:
            rep.duplicate_of = original.filename
            rep.issues.append(f"duplicate of {original.filename}")
            rep.passed = False
        else:
            kept.append(rep)


def analyze_quality(paths: list[Path]) -> list[QualityReport]:
    reports = [analyze_file(p, photo_id=f"p{i + 1:02d}") for i, p in enumerate(paths)]
    mark_duplicates(reports)
    return reports
