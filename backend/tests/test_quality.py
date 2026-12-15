"""Normal and edge cases for the OpenCV quality tool."""
import shutil

import cv2
import numpy as np

from app.tools.quality import analyze_quality
from conftest import textured


def by_name(reports):
    return {r.filename: r for r in reports}


def test_sharp_photo_passes(make_jpg):
    r = analyze_quality([make_jpg("sharp.jpg", textured())])[0]
    assert r.valid and r.passed, r.issues
    assert r.quality_score > 70


def test_blurry_photo_rejected(make_jpg):
    blurred = cv2.GaussianBlur(textured(), (0, 0), 8)
    r = analyze_quality([make_jpg("blurry.jpg", blurred)])[0]
    assert not r.passed
    assert any("blurry" in i for i in r.issues)


def test_shallow_depth_of_field_not_rejected(make_jpg):
    """Blurred background + sharp subject must pass (region sharpness, not whole image)."""
    img = cv2.GaussianBlur(textured(), (0, 0), 8)
    img[400:800, 600:1000] = textured(seed=1)[400:800, 600:1000]
    r = analyze_quality([make_jpg("bokeh.jpg", img)])[0]
    assert r.passed, r.issues


def test_too_dark_rejected(make_jpg):
    dark = (textured(base=12, amp=6) * 0.25).astype(np.uint8)
    r = analyze_quality([make_jpg("dark.jpg", dark)])[0]
    assert any("too dark" in i for i in r.issues)


def test_low_key_photo_with_lit_subject_passes(make_jpg):
    img = (textured(base=12, amp=6) * 0.25).astype(np.uint8)
    img[300:800, 500:1100] = textured(seed=2, base=200)[300:800, 500:1100]   # bright subject
    r = analyze_quality([make_jpg("lowkey.jpg", img)])[0]
    assert not any("too dark" in i for i in r.issues)


def test_low_resolution_flagged(make_jpg):
    small = cv2.resize(textured(), (800, 600))
    r = analyze_quality([make_jpg("small.jpg", small)])[0]
    assert any("low resolution" in i for i in r.issues)


def test_exact_and_near_duplicates(make_jpg, tmp_path):
    a = make_jpg("a.jpg", textured())
    copy = tmp_path / "copy.jpg"
    shutil.copy(a, copy)
    near = make_jpg("near.jpg", cv2.convertScaleAbs(textured(), alpha=1.0, beta=4))   # slightly brighter
    other = make_jpg("other.jpg", np.ascontiguousarray(textured(seed=5)[:, ::-1]))     # mirrored = different
    reps = by_name(analyze_quality([a, copy, near, other]))
    dups = [n for n, r in reps.items() if r.duplicate_of]
    assert len(dups) == 2 and "other.jpg" not in dups


def test_fake_image_file(tmp_path):
    fake = tmp_path / "broken.jpg"
    fake.write_text("this is not an image")
    r = analyze_quality([fake])[0]
    assert not r.valid and any("not a valid image" in i for i in r.issues)


def test_unsupported_extension(tmp_path):
    pdf = tmp_path / "menu.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    r = analyze_quality([pdf])[0]
    assert not r.valid and any("unsupported" in i for i in r.issues)
