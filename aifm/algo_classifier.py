"""Zero-dependency algorithmic CV, motion, and byte-entropy fallback classifiers."""

import math
import re
import shutil
import struct
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ALGO_CLASSIFIER_VERSION = "1.0.0"

CODE_MARKERS_RE = re.compile(
    r"(\bdef\s+\w+\s*\(|\bclass\s+\w+|\bfunction\s+\w+|\bimport\s+\w+|#include\s+<|\bconst\s+\w+\s*=|\blet\s+\w+\s*=)"
)


def shannon_entropy(data: bytes) -> float:
    """Compute Shannon entropy in bits/byte over raw bytes."""
    if not data:
        return 0.0
    total = float(len(data))
    counts = Counter(data)
    ent = 0.0
    for c in counts.values():
        p = c / total
        ent -= p * math.log2(p)
    return round(ent, 3)


def algo_classify_bytes(data: bytes) -> Dict[str, Any]:
    """Classify arbitrary file bytes using entropy, printability, and structural cues."""
    sample = data[:16384]
    if not sample:
        return {
            "label": "empty_file",
            "entropy": 0.0,
            "printable_ratio": 1.0,
            "description": "Empty file (0 bytes)",
            "backend": "algo_bytes",
        }
    ent = shannon_entropy(sample)
    printable = sum(1 for b in sample if 32 <= b <= 126 or b in (9, 10, 13)) / float(len(sample))

    if b"\x00" in sample[:2048] or printable < 0.65:
        label = "high_entropy_binary" if ent >= 6.8 else "structured_binary"
        return {
            "label": label,
            "entropy": ent,
            "printable_ratio": round(printable, 3),
            "description": "Algorithmic byte profile: %s (entropy=%.2f bits/B)" % (label, ent),
            "backend": "algo_bytes",
        }

    text = sample.decode("utf-8", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if CODE_MARKERS_RE.search(text) or text.lstrip().startswith(("#!", "{", "<?xml")):
        label = "source_code_text"
    elif len(lines) >= 2:
        comma_counts = [ln.count(",") for ln in lines[:8]]
        tab_counts = [ln.count("\t") for ln in lines[:8]]
        if (min(comma_counts) >= 1 and len(set(comma_counts)) <= 2) or (
            min(tab_counts) >= 1 and len(set(tab_counts)) <= 2
        ):
            label = "tabular_text"
        else:
            label = "natural_language_doc"
    else:
        label = "natural_language_doc"

    return {
        "label": label,
        "entropy": ent,
        "printable_ratio": round(printable, 3),
        "description": "Algorithmic text profile: %s (%d lines, entropy=%.2f)" % (label, len(lines), ent),
        "backend": "algo_bytes",
    }


def _read_bmp_rgb_grid(bmp_path: Path) -> Optional[Tuple[int, int, List[Tuple[int, int, int]]]]:
    try:
        raw = bmp_path.read_bytes()
    except OSError:
        return None
    if len(raw) < 54 or raw[:2] != b"BM":
        return None
    offset = struct.unpack_from("<I", raw, 10)[0]
    width, height = struct.unpack_from("<ii", raw, 18)
    bpp = struct.unpack_from("<H", raw, 28)[0]
    comp = struct.unpack_from("<I", raw, 30)[0]
    if bpp not in (24, 32) or comp != 0 or width <= 0 or height == 0:
        return None

    abs_h = abs(height)
    top_down = height < 0
    bytes_px = bpp // 8
    stride = ((width * bytes_px + 3) // 4) * 4
    pixels: List[Tuple[int, int, int]] = []
    rows = range(abs_h) if top_down else range(abs_h - 1, -1, -1)
    for r_idx in rows:
        row_start = offset + r_idx * stride
        if row_start + width * bytes_px > len(raw):
            return None
        for x in range(width):
            px_off = row_start + x * bytes_px
            b = raw[px_off]
            g = raw[px_off + 1]
            r = raw[px_off + 2]
            pixels.append((r, g, b))
    return width, abs_h, pixels


def _sample_rgb_grid(path: Path) -> Optional[Tuple[int, int, List[Tuple[int, int, int]]]]:
    grid = _read_bmp_rgb_grid(path)
    if grid is not None:
        return grid
    sips = shutil.which("sips")
    if sips:
        with tempfile.TemporaryDirectory() as tmp:
            out_bmp = Path(tmp) / "sample.bmp"
            try:
                res = subprocess.run(
                    [sips, "-Z", "32", "-s", "format", "bmp", str(path), "--out", str(out_bmp)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
                if res.returncode == 0 and out_bmp.is_file():
                    grid = _read_bmp_rgb_grid(out_bmp)
                    if grid is not None:
                        return grid
            except Exception:
                pass
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        with tempfile.TemporaryDirectory() as tmp:
            out_bmp = Path(tmp) / "sample.bmp"
            try:
                res = subprocess.run(
                    [ffmpeg, "-hide_banner", "-y", "-i", str(path), "-frames:v", "1", "-vf", "scale=32:32", str(out_bmp)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
                if res.returncode == 0 and out_bmp.is_file():
                    return _read_bmp_rgb_grid(out_bmp)
            except Exception:
                pass
    return None


def _extract_ascii_hints(path: Path) -> List[str]:
    hints: List[str] = []
    try:
        head = path.read_bytes()[:4096].lower()
    except OSError:
        return hints
    if b"screenshot" in head:
        hints.append("screenshot_or_document")
    if b"iphone" in head or b"canon" in head or b"nikon" in head or b"sony" in head:
        hints.append("camera_photo")
    return hints


def algo_classify_image(path: Path) -> Dict[str, Any]:
    """Algorithmic CV feature classifier (color histogram, edges, ASCII hints) with zero ML deps."""
    grid = _sample_rgb_grid(path)
    labels: List[str] = _extract_ascii_hints(path)
    if grid is None:
        return {
            "labels": sorted(set(labels)) or ["general_image"],
            "description": "Algorithmic image fallback (metadata-only)",
            "nsfw_risk": False,
            "backend": "algo_cv",
            "version": ALGO_CLASSIFIER_VERSION,
        }

    w, h, pixels = grid
    n = float(max(1, len(pixels)))
    bright = dark = green = blue_teal = warm_skin = 0

    lums = [0.299 * r + 0.587 * g + 0.114 * b for r, g, b in pixels]
    for r, g, b in pixels:
        if r > 215 and g > 215 and b > 215:
            bright += 1
        if max(r, g, b) < 45:
            dark += 1
        if g > r + 15 and g >= b:
            green += 1
        if b > r + 15 and g >= r + 10:
            blue_teal += 1
        if r > 95 and g > 40 and b > 20 and r > g and r > b and (r - min(g, b)) > 15:
            warm_skin += 1

    edge_hits = 0
    edge_total = 0
    for y in range(h - 1):
        row_off = y * w
        for x in range(w - 1):
            cur = lums[row_off + x]
            dx = abs(cur - lums[row_off + x + 1])
            dy = abs(cur - lums[row_off + w + x])
            edge_total += 1
            if dx + dy > 45.0:
                edge_hits += 1

    bright_ratio = bright / n
    dark_ratio = dark / n
    green_ratio = green / n
    blue_ratio = blue_teal / n
    warm_ratio = warm_skin / n
    edge_density = (edge_hits / float(edge_total)) if edge_total else 0.0

    if bright_ratio >= 0.45 and edge_density >= 0.08:
        labels.append("screenshot_or_document")
    if green_ratio + blue_ratio >= 0.40:
        labels.append("aquatic_or_nature")
        if green_ratio >= 0.25:
            labels.append("green_foliage")
        if blue_ratio >= 0.25:
            labels.append("water_scene")
    if warm_ratio >= 0.30 and edge_density < 0.35:
        labels.append("portrait_or_warm_scene")
    if dark_ratio >= 0.70:
        labels.append("dark_or_night_scene")
    if not labels:
        labels.append("general_image")

    uniq = sorted(set(labels))
    return {
        "labels": uniq,
        "description": "Algorithmic CV (%dx%d): %s" % (w, h, ", ".join(uniq)),
        "nsfw_risk": False,
        "backend": "algo_cv",
        "version": ALGO_CLASSIFIER_VERSION,
        "features": {
            "bright_ratio": round(bright_ratio, 3),
            "green_ratio": round(green_ratio, 3),
            "blue_teal_ratio": round(blue_ratio, 3),
            "warm_ratio": round(warm_ratio, 3),
            "edge_density": round(edge_density, 3),
        },
    }


def algo_motion_between_frames(frame_paths: List[Path]) -> str:
    """Estimate motion intensity across sampled keyframes via mean pixel delta."""
    grids = []
    for fp in frame_paths[:8]:
        g = _sample_rgb_grid(fp)
        if g is not None:
            grids.append(g)
    if len(grids) < 2:
        return "unknown"

    deltas = []
    for i in range(len(grids) - 1):
        w1, h1, p1 = grids[i]
        w2, h2, p2 = grids[i + 1]
        if w1 != w2 or h1 != h2 or not p1:
            continue
        diff = sum(
            abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])
            for a, b in zip(p1, p2)
        ) / (3.0 * len(p1))
        deltas.append(diff)
    if not deltas:
        return "unknown"
    mean_delta = sum(deltas) / len(deltas)
    if mean_delta < 8.0:
        return "static_or_calm"
    if mean_delta < 28.0:
        return "moderate_motion"
    return "high_action"
