"""Zero-bloat local vision / tiny-VLM cascade for image & keyframe understanding."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from aifm.algo_classifier import algo_classify_image

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_OLLAMA_MODEL = "moondream"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

APPLE_VISION_SWIFT = r"""
import Foundation
import Vision
import AppKit

guard CommandLine.arguments.count > 1 else { exit(1) }
let path = CommandLine.arguments[1]
let url = URL(fileURLWithPath: path)
guard let img = NSImage(contentsOf: url),
      let tiff = img.tiffRepresentation,
      let rep = NSBitmapImageRep(data: tiff),
      let cg = rep.cgImage else {
    exit(2)
}
let req = VNClassifyImageRequest()
let handler = VNImageRequestHandler(cgImage: cg, options: [:])
try handler.perform([req])
let results = (req.results ?? [])
    .filter { $0.confidence >= 0.25 }
    .prefix(6)
    .map { $0.identifier.replacingOccurrences(of: "_", with: " ") }
let payload: [String: Any] = ["labels": Array(results)]
let data = try JSONSerialization.data(withJSONObject: payload, options: [])
if let text = String(data: data, encoding: .utf8) {
    print(text)
}
"""


def is_loopback_url(url: str) -> bool:
    """Return True only if url uses http(s) on a local loopback host."""
    try:
        parsed = urllib.parse.urlparse(str(url))
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    return host in LOOPBACK_HOSTS


def _load_cache(cache_file: Path) -> Dict[str, Any]:
    if not cache_file.is_file():
        return {}
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_cache(cache_file: Path, cache: Dict[str, Any]) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(cache, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(str(cache_file), 0o600)
    except OSError:
        pass


def _empty_result(backend: str = "none") -> Dict[str, Any]:
    return {"labels": [], "description": "", "nsfw_risk": False, "backend": backend}


def _normalize_payload(data: Dict[str, Any], backend: str) -> Dict[str, Any]:
    raw_labels = data.get("labels") or []
    labels = [str(x).strip().lower() for x in raw_labels if str(x).strip()]
    desc = str(data.get("description") or "").strip()
    if not desc and labels:
        desc = "Detected: " + ", ".join(labels[:5])
    return {
        "labels": labels,
        "description": desc,
        "nsfw_risk": bool(data.get("nsfw_risk", False)),
        "backend": backend,
    }


def _downscale_for_vlm(path: Path, tmp_dir: Path) -> Path:
    """Downscale large photos with macOS sips for fast VLM inference."""
    sips = shutil.which("sips")
    if not sips:
        return path
    scaled = tmp_dir / "scaled.jpg"
    try:
        res = subprocess.run(
            [sips, "-Z", "512", "-s", "format", "jpeg", str(path), "--out", str(scaled)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and scaled.is_file():
            return scaled
    except Exception:
        pass
    return path


def _try_hook(path: Path, hook: Any) -> Optional[Dict[str, Any]]:
    if not hook:
        return None
    cmd = list(hook) if isinstance(hook, (list, tuple)) else [str(hook)]
    cmd.append(str(path))
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        parsed = json.loads(proc.stdout.strip())
        if isinstance(parsed, dict):
            return _normalize_payload(parsed, "hook")
    except Exception:
        return None
    return None


def _try_ollama(path: Path, ollama_url: str, model: str) -> Optional[Dict[str, Any]]:
    if not is_loopback_url(ollama_url):
        raise ValueError("Refusing non-loopback Ollama URL: %s" % ollama_url)

    with tempfile.TemporaryDirectory() as tmp:
        target = _downscale_for_vlm(path, Path(tmp))
        try:
            img_b64 = base64.b64encode(target.read_bytes()).decode("ascii")
        except OSError:
            return None

    prompt = (
        "Identify the main objects or scene in this image. Reply ONLY as compact JSON: "
        '{"labels": ["..."], "description": "short 1-line summary", "nsfw_risk": false}.'
    )
    body = json.dumps({
        "model": model,
        "prompt": prompt,
        "images": [img_b64],
        "stream": False,
        "format": "json",
    }).encode("utf-8")

    req = urllib.request.Request(
        ollama_url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        response_text = str(raw.get("response") or "").strip()
        if not response_text:
            return None
        parsed = json.loads(response_text)
        if isinstance(parsed, dict):
            return _normalize_payload(parsed, "ollama:%s" % model)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return None


def _try_apple_vision(path: Path, cache_dir: Path) -> Optional[Dict[str, Any]]:
    if sys.platform != "darwin":
        return None
    swift = shutil.which("swift")
    swiftc = shutil.which("swiftc")
    if not swift and not swiftc:
        return None

    cache_dir.mkdir(parents=True, exist_ok=True)
    helper_bin = cache_dir / ".vision_classify"
    if not helper_bin.is_file() and swiftc:
        src = cache_dir / ".vision_classify.swift"
        src.write_text(APPLE_VISION_SWIFT, encoding="utf-8")
        try:
            subprocess.run(
                [swiftc, "-O", str(src), "-o", str(helper_bin)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
                check=False,
            )
        except Exception:
            pass
        finally:
            try:
                src.unlink()
            except OSError:
                pass

    cmd = [str(helper_bin), str(path)] if helper_bin.is_file() else [swift, "-", str(path)]
    stdin_text = None if helper_bin.is_file() else APPLE_VISION_SWIFT
    try:
        proc = subprocess.run(
            cmd,
            input=stdin_text,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        parsed = json.loads(proc.stdout.strip())
        if isinstance(parsed, dict):
            return _normalize_payload(parsed, "apple_vision")
    except Exception:
        return None
    return None


def classify_image(
    path: Path,
    sha256: str,
    cache_dir: Path,
    policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify an image using cache -> hook -> loopback Ollama -> Apple Vision -> none."""
    cfg = policy or {}
    ollama_url = str(cfg.get("ollama_url") or DEFAULT_OLLAMA_URL)
    if not is_loopback_url(ollama_url):
        raise ValueError("Refusing non-loopback Ollama URL: %s" % ollama_url)

    if not cfg.get("vlm_enabled", True):
        return _empty_result("none")

    cache_file = Path(cache_dir) / "vlm_cache.json"
    cache = _load_cache(cache_file)
    if sha256 and sha256 in cache:
        cached = dict(cache[sha256])
        cached["backend"] = "cache"
        return cached

    result = _try_hook(path, cfg.get("local_vision_hook"))
    if result is None and cfg.get("use_ollama", True):
        result = _try_ollama(path, ollama_url, str(cfg.get("vlm_model") or DEFAULT_OLLAMA_MODEL))
    if result is None and cfg.get("use_apple_vision", True):
        result = _try_apple_vision(path, Path(cache_dir))
    if result is None and cfg.get("use_algo_fallback", True):
        result = algo_classify_image(path)

    if result is None:
        return _empty_result("none")

    if sha256:
        cache[sha256] = result
        _save_cache(cache_file, cache)
    return result
