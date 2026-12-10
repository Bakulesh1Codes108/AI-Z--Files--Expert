"""Offline-first deep metadata inspector, encryption guide, and user-notes merger."""

import csv
import json
import re
import shutil
import sqlite3
import struct
import subprocess
import tarfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from aifm import SCHEMA_VERSION, __version__
from aifm.algo_classifier import algo_classify_bytes
from aifm.feedback import predict_from_learned
from aifm.scanner import sha256_file
from aifm.security import scan_file_security
from aifm.video import analyze_video
from aifm.vlm import classify_image

DEFAULT_TOPIC_RULES: Dict[str, List[str]] = {
    "Family": ["family", "birthday", "wedding", "mom", "dad", "kids", "vacation", "portrait", "home"],
    "Aquarium-Shrimp": ["shrimp", "fish", "aquarium", "tank", "moss", "betta", "guppy", "planted", "coral"],
    "Tutorials-Courses": ["tutorial", "course", "lecture", "lesson", "howto", "guide", "workshop", "podcast"],
    "Travel-Vlogs": ["vlog", "travel", "trip", "beach", "mountain", "tour"],
    "Finance-Receipts": ["invoice", "receipt", "tax", "bank", "budget", "statement", "expense"],
    "Code-Projects": ["src", "test", "script", "module", "api", "app", "server", "cli"],
}

VIDEO_EXTS = frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"})
TEXT_EXTS = frozenset({
    ".txt", ".md", ".markdown", ".py", ".js", ".mjs", ".cjs", ".ts",
    ".tsx", ".jsx", ".go", ".rs", ".java", ".c", ".cpp", ".h", ".swift",
    ".sh", ".zsh", ".html", ".css", ".sql", ".yaml", ".yml", ".toml", ".ini", ".rtf",
})
GENERIC_CAM_RE = re.compile(r"^(img|dsc|vid|mov|pxl|screenshot|capture)[_-]?\d+", re.I)


def detect_encryption(path: Path, ext: str) -> Tuple[bool, str]:
    """Detect password-protected/encrypted files and return user-facing guidance."""
    low = ext.lower()
    if low == ".zip":
        try:
            with zipfile.ZipFile(str(path), "r") as zf:
                infos = zf.infolist()
                if any(info.flag_bits & 0x1 for info in infos):
                    return True, (
                        "Password-protected ZIP archive (%d entries visible in header, contents locked). "
                        "Cannot inspect internal files without unlocking; use `aifm note` to add your own description."
                        % len(infos)
                    )
        except Exception:
            pass
    elif low == ".pdf":
        try:
            raw = path.read_bytes()
            window = raw[:8192] + raw[-16384:]
            if b"/Encrypt" in window:
                return True, (
                    "Password-protected PDF (/Encrypt flag present). "
                    "Outer metadata only was checked; cannot read text pages without unlocking. "
                    "Use `aifm note` to label this file safely."
                )
        except OSError:
            pass
    elif low in (".docx", ".xlsx", ".pptx"):
        try:
            with path.open("rb") as h:
                head = h.read(8)
            if head == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                return True, (
                    "Password-protected Office document (OLE encrypted container). "
                    "Cannot extract XML text without unlocking; use `aifm note` to label this file."
                )
        except OSError:
            pass
    return False, ""


def _image_dimensions(path: Path) -> Optional[Tuple[int, int]]:
    try:
        with path.open("rb") as h:
            head = h.read(32)
            if head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) >= 24:
                w, h_px = struct.unpack(">II", head[16:24])
                return int(w), int(h_px)
            if head.startswith((b"GIF87a", b"GIF89a")) and len(head) >= 10:
                w, h_px = struct.unpack("<HH", head[6:10])
                return int(w), int(h_px)
            if head.startswith(b"\xff\xd8"):
                h.seek(2)
                while True:
                    marker = h.read(2)
                    if len(marker) < 2:
                        break
                    while marker[0] == 0xFF and marker[1] == 0xFF:
                        marker = b"\xff" + h.read(1)
                    if marker[0] != 0xFF:
                        break
                    code = marker[1]
                    if code in (0xD8, 0xD9, 0x01) or (0xD0 <= code <= 0xD7):
                        continue
                    seg_len_bytes = h.read(2)
                    if len(seg_len_bytes) < 2:
                        break
                    seg_len = struct.unpack(">H", seg_len_bytes)[0]
                    if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
                        data = h.read(5)
                        if len(data) == 5:
                            h_px, w = struct.unpack(">HH", data[1:5])
                            return int(w), int(h_px)
                        break
                    h.seek(max(0, seg_len - 2), 1)
    except Exception:
        return None
    return None


def _inspect_text(path: Path) -> Tuple[str, List[str]]:
    try:
        raw = path.read_bytes()[:8192]
        text = raw.decode("utf-8", errors="replace")
    except OSError:
        return "Unreadable text file", []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    first = lines[0][:120] if lines else "(empty file)"
    return "Text/code (%d+ lines): %s" % (len(lines), first), []


def _inspect_office(path: Path, ext: str) -> str:
    try:
        with zipfile.ZipFile(str(path), "r") as zf:
            names = set(zf.namelist())
            snippet = ""
            if ext == ".docx" and "word/document.xml" in names:
                root = ET.fromstring(zf.read("word/document.xml")[:65536])
                words = [el.text.strip() for el in root.iter() if el.tag.endswith("}t") and el.text]
                snippet = " ".join(words)[:160]
            elif ext == ".xlsx" and "xl/sharedStrings.xml" in names:
                root = ET.fromstring(zf.read("xl/sharedStrings.xml")[:65536])
                cells = [el.text.strip() for el in root.iter() if el.tag.endswith("}t") and el.text]
                snippet = ", ".join(cells[:8])[:160]
            elif ext == ".pptx":
                slides = [n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
                return "Presentation (%d slides)" % len(slides)
            return ("Office doc: %s" % snippet) if snippet else ("Office doc (%d parts)" % len(names))
    except Exception:
        return "Office document (%s)" % ext


def _inspect_pdf(path: Path) -> str:
    try:
        raw = path.read_bytes()[:65536]
        ver = raw[:8].decode("ascii", errors="ignore").strip()
        title_m = re.search(rb"/Title\s*\(([^)]{1,120})\)", raw)
        count_m = re.search(rb"/Count\s+(\d+)", raw)
        parts = [ver or "PDF"]
        if count_m:
            parts.append("%s pages" % count_m.group(1).decode("ascii", errors="ignore"))
        if title_m:
            parts.append("title=%s" % title_m.group(1).decode("utf-8", errors="replace"))
        return "; ".join(parts)
    except Exception:
        return "PDF document"


def _inspect_data(path: Path, ext: str) -> str:
    if ext == ".json":
        try:
            obj = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(obj, dict):
                keys = list(obj.keys())[:8]
                return "JSON object (keys: %s)" % ", ".join(str(k) for k in keys)
            if isinstance(obj, list):
                return "JSON array (%d items)" % len(obj)
        except Exception:
            return "JSON file"
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        try:
            with path.open("r", encoding="utf-8", errors="replace") as h:
                reader = list(csv.reader(h, delimiter=delim))
            cols = len(reader[0]) if reader else 0
            headers = ", ".join(reader[0][:6]) if reader else ""
            return "Tabular %s (%d cols, %d rows: %s)" % (ext.lstrip("."), cols, max(0, len(reader) - 1), headers)
        except Exception:
            return "Tabular data (%s)" % ext
    if ext in (".sqlite", ".db"):
        uri = "file:%s?mode=ro" % path.resolve().as_posix()
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=2.0)
            rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
            conn.close()
            tables = [r[0] for r in rows]
            return "SQLite DB (%d tables: %s)" % (len(tables), ", ".join(tables[:8]))
        except Exception:
            return "SQLite database"
    return "Structured data (%s)" % ext


def _inspect_archive(path: Path, ext: str) -> str:
    if ext == ".zip":
        try:
            with zipfile.ZipFile(str(path), "r") as zf:
                names = zf.namelist()
                return "ZIP archive (%d entries: %s)" % (len(names), ", ".join(names[:5]))
        except Exception:
            return "ZIP archive"
    if ext in (".tar", ".gz", ".tgz", ".bz2", ".xz"):
        try:
            with tarfile.open(str(path), "r:*") as tf:
                names = tf.getnames()
                return "TAR archive (%d entries: %s)" % (len(names), ", ".join(names[:5]))
        except Exception:
            pass
    return "Archive (%s)" % ext


def _mdls_metadata(path: Path) -> Tuple[List[str], str]:
    mdls = shutil.which("mdls")
    if not mdls:
        return [], ""
    try:
        proc = subprocess.run(
            [mdls, "-name", "kMDItemKeywords", "-name", "kMDItemAcquisitionMake", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            timeout=2,
            check=False,
        )
        if proc.returncode != 0:
            return [], ""
        keywords: List[str] = []
        camera_make = ""
        for line in proc.stdout.splitlines():
            if "kMDItemKeywords" in line:
                keywords.extend(x.strip().lower() for x in re.findall(r'"([^"]{2,40})"', line) if x.strip())
            elif "kMDItemAcquisitionMake" in line:
                m = re.search(r'=\s*"([^"]+)"', line)
                if m:
                    camera_make = m.group(1).strip()
        return keywords, camera_make
    except Exception:
        return [], ""


def _assign_topic(rel_path: str, tags: List[str], category: str, policy: Dict[str, Any]) -> str:
    rules = policy.get("topic_rules") or DEFAULT_TOPIC_RULES
    haystack = (rel_path + " " + " ".join(tags)).lower()
    for topic, keywords in rules.items():
        for kw in keywords:
            pat = r"(?<![a-z0-9])" + re.escape(str(kw).lower()) + r"(?![a-z0-9])"
            if re.search(pat, haystack):
                return str(topic)
    fallback = {
        "images": "Photos-Unsorted",
        "audio_video": "Media",
        "docs": "Documents",
        "code": "Code",
        "data": "Data",
        "archives": "Archives",
    }
    return fallback.get(category, "Unsorted")


def enrich_files(
    files: List[Dict[str, Any]],
    root: Path,
    policy: Optional[Dict[str, Any]] = None,
    user_notes: Optional[Dict[str, Any]] = None,
    learned_rules: Optional[List[Dict[str, Any]]] = None,
    use_vlm: bool = True,
    progress_cb: Optional[Callable[[int, int, str, str], None]] = None,
) -> List[Dict[str, Any]]:
    """Enrich scanned file entries with offline metadata, encryption notices, learned rules, and user notes."""
    cfg = policy or {}
    notes = user_notes or {}
    learned = learned_rules or []
    resolved_root = Path(root).resolve()
    cache_dir = resolved_root / ".aifm"
    enriched: List[Dict[str, Any]] = []
    total = len(files)

    for idx, base in enumerate(files, start=1):
        item = dict(base)
        rel = str(item["path"])
        if progress_cb:
            low_rel = rel.lower()
            safe_lbl = "[Protected Check]" if any(k in low_rel for k in ("nsfw", "private", "adult", "secret")) else Path(rel).name
            progress_cb(idx, total, safe_lbl, "Inspecting %d/%d: %s" % (idx, total, safe_lbl))
        full_path = resolved_root / rel
        ext = str(item.get("ext") or "").lower()
        cat = str(item.get("category") or "unknown")
        tags: List[str] = []
        desc = ""
        confidence = "medium"
        needs_ai_review = False
        needs_lookup = False
        vlm_nsfw_risk = False

        encrypted, enc_notice = detect_encryption(full_path, ext)
        item["encrypted"] = encrypted
        item["encryption_notice"] = enc_notice
        sec = scan_file_security(full_path, rel, cat)
        item["threat_level"] = sec["threat_level"]
        item["security_flags"] = sec["security_flags"]
        item["security_notice"] = sec["security_notice"]
        item["aifm_version"] = __version__
        item["schema_version"] = SCHEMA_VERSION
        classifier_backend = "local_metadata"

        if sec["threat_level"] == "high":
            desc = sec["security_notice"]
            confidence = "high"
        elif encrypted:
            desc = enc_notice
            confidence = "low"
        elif cat == "images":
            dims = _image_dimensions(full_path)
            dim_str = "%dx%d" % dims if dims else "unknown dimensions"
            file_sha = str(item.get("sha256") or "")
            if use_vlm and not file_sha:
                try:
                    file_sha = sha256_file(full_path)
                    item["sha256"] = file_sha
                except OSError:
                    file_sha = ""
            vlm_res = classify_image(full_path, file_sha, cache_dir, policy=cfg) if use_vlm else {"labels": [], "description": "", "nsfw_risk": False, "backend": "none"}
            classifier_backend = str(vlm_res.get("backend") or "none")
            tags.extend(vlm_res.get("labels") or [])
            md_kw, camera_make = _mdls_metadata(full_path)
            tags.extend(md_kw)
            if camera_make:
                item["camera_make"] = camera_make
            vlm_nsfw_risk = bool(vlm_res.get("nsfw_risk", False))
            vlm_desc = str(vlm_res.get("description") or "").strip()
            desc = ("Image (%s): %s" % (dim_str, vlm_desc)) if vlm_desc else ("Image (%s)" % dim_str)
            if (not tags or tags == ["general_image"]) and GENERIC_CAM_RE.match(item.get("name", "")):
                needs_ai_review = True
                confidence = "low"
            else:
                confidence = "high" if tags else "medium"
        elif cat == "audio_video" and ext in VIDEO_EXTS:
            file_sha = str(item.get("sha256") or "")
            if use_vlm and not file_sha:
                try:
                    file_sha = sha256_file(full_path)
                    item["sha256"] = file_sha
                except OSError:
                    file_sha = ""
            vid_res = analyze_video(full_path, file_sha, cache_dir, policy=cfg, use_vlm=use_vlm)
            item["video"] = {
                "duration_sec": vid_res["duration_sec"],
                "resolution": vid_res["resolution"],
                "codec": vid_res["codec"],
                "motion_profile": vid_res["motion_profile"],
                "scenes": vid_res["scenes"],
            }
            tags.extend(vid_res.get("tags") or [])
            stem_words = [
                w for w in re.findall(r"[a-z]{3,}", Path(rel).stem.lower())
                if w not in ("video", "vid", "mov", "mp4", "mkv", "webm", "1080p", "720p", "4k", "download", "downloaded")
            ]
            for sw in stem_words[:6]:
                if sw not in tags:
                    tags.append(sw)
            md_kw, _ = _mdls_metadata(full_path)
            tags.extend(md_kw)
            vlm_nsfw_risk = bool(vid_res.get("nsfw_risk", False))
            base_vdesc = str(vid_res.get("description") or "").strip()
            if stem_words and ("About:" not in base_vdesc):
                about_str = "About: %s" % " ".join(stem_words[:6])
                desc = "%s | %s" % (base_vdesc, about_str) if base_vdesc else about_str
            else:
                desc = base_vdesc
            classifier_backend = "video_pipeline"
            confidence = "high" if tags else "medium"
        elif ext in (".docx", ".xlsx", ".pptx"):
            desc = _inspect_office(full_path, ext)
            confidence = "high"
        elif ext == ".pdf":
            desc = _inspect_pdf(full_path)
        elif ext in TEXT_EXTS or cat == "code":
            desc, extra_tags = _inspect_text(full_path)
            tags.extend(extra_tags)
            confidence = "high"
        elif cat == "data":
            desc = _inspect_data(full_path, ext)
            confidence = "high"
        elif cat == "archives":
            desc = _inspect_archive(full_path, ext)
        else:
            try:
                raw_sample = full_path.read_bytes()[:16384]
            except OSError:
                raw_sample = b""
            algo_b = algo_classify_bytes(raw_sample)
            classifier_backend = algo_b["backend"]
            desc = "Unrecognized %s file (%s); %s" % (cat, item.get("magic") or ext, algo_b["description"])
            tags.append(algo_b["label"])
            confidence = "low"
            needs_lookup = True

        item["classifier_backend"] = classifier_backend

        tags = sorted(set(t.lower() for t in tags if t))
        topic = _assign_topic(rel, tags, cat, cfg)
        source_label = "local"

        # Apply self-improving user corrections when available.
        item["tags"] = tags
        learned_hit = predict_from_learned(item, learned, correction_type="topic")
        if learned_hit and not item.get("threat_level") == "high":
            topic = str(learned_hit["right_label"])
            item["learned_rule_id"] = learned_hit["id"]
            source_label = "learned"

        item["description"] = desc
        item["tags"] = tags
        item["topic"] = topic
        item["confidence"] = confidence
        item["needs_ai_review"] = needs_ai_review
        item["needs_lookup"] = needs_lookup
        item["vlm_nsfw_risk"] = vlm_nsfw_risk
        item["source"] = source_label

        # User-supplied notes/overrides always take precedence over automated guesses.
        note = notes.get(item["id"])
        if isinstance(note, dict):
            if note.get("description"):
                item["description"] = str(note["description"])
            if note.get("topic"):
                item["topic"] = str(note["topic"])
            if isinstance(note.get("tags"), list):
                item["tags"] = sorted(set(str(t).lower() for t in note["tags"] if str(t).strip()))
            item["needs_ai_review"] = False
            item["needs_lookup"] = False
            item["source"] = "user"

        enriched.append(item)

    return enriched
