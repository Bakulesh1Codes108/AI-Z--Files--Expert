"""Deterministic local directory scanner with magic sniffing and hard-link awareness."""

import hashlib
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

DEFAULT_EXCLUDES = frozenset({
    ".git",
    ".aifm",
    ".superpowers",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".DS_Store",
})

EXT_CATEGORIES = {
    # Images
    ".jpg": "images", ".jpeg": "images", ".png": "images", ".gif": "images",
    ".webp": "images", ".heic": "images", ".heif": "images", ".bmp": "images",
    ".tiff": "images", ".tif": "images", ".svg": "images",
    ".raw": "images", ".cr2": "images", ".nef": "images", ".dng": "images",
    # Videos & Audio
    ".mp4": "audio_video", ".mov": "audio_video", ".mkv": "audio_video",
    ".avi": "audio_video", ".webm": "audio_video", ".m4v": "audio_video",
    ".mp3": "audio_video", ".m4a": "audio_video", ".wav": "audio_video",
    ".flac": "audio_video", ".ogg": "audio_video",
    # Documents
    ".pdf": "docs", ".doc": "docs", ".docx": "docs", ".xls": "docs",
    ".xlsx": "docs", ".ppt": "docs", ".pptx": "docs", ".txt": "docs",
    ".md": "docs", ".markdown": "docs", ".rtf": "docs", ".odt": "docs",
    # Archives
    ".zip": "archives", ".tar": "archives", ".gz": "archives", ".tgz": "archives",
    ".bz2": "archives", ".xz": "archives", ".7z": "archives", ".rar": "archives",
    # Code
    ".py": "code", ".js": "code", ".mjs": "code", ".cjs": "code",
    ".ts": "code", ".tsx": "code", ".jsx": "code", ".go": "code",
    ".rs": "code", ".java": "code", ".c": "code", ".cpp": "code",
    ".h": "code", ".swift": "code", ".sh": "code", ".zsh": "code",
    ".html": "code", ".css": "code", ".sql": "code",
    # Structured Data
    ".json": "data", ".yaml": "data", ".yml": "data", ".toml": "data",
    ".csv": "data", ".tsv": "data", ".xml": "data", ".sqlite": "data",
    ".db": "data", ".ini": "data", ".cfg": "data",
    # Binaries / Executables
    ".exe": "binaries", ".dll": "binaries", ".so": "binaries",
    ".dylib": "binaries", ".bin": "binaries", ".app": "binaries",
}

MAGIC_SIGNATURES: Tuple[Tuple[int, bytes, str, str], ...] = (
    (0, b"\x89PNG\r\n\x1a\n", "images", "png_magic"),
    (0, b"\xff\xd8\xff", "images", "jpeg_magic"),
    (0, b"GIF87a", "images", "gif_magic"),
    (0, b"GIF89a", "images", "gif_magic"),
    (0, b"%PDF-", "docs", "pdf_magic"),
    (0, b"PK\x03\x04", "archives", "zip_magic"),
    (0, b"PK\x05\x06", "archives", "zip_magic"),
    (0, b"\x1f\x8b\x08", "archives", "gzip_magic"),
    (0, b"7z\xbc\xaf\x27\x1c", "archives", "7z_magic"),
    (0, b"Rar!\x1a\x07", "archives", "rar_magic"),
    (0, b"SQLite format 3\x00", "data", "sqlite_magic"),
    (0, b"ID3", "audio_video", "mp3_magic"),
    (0, b"OggS", "audio_video", "ogg_magic"),
    (0, b"fLaC", "audio_video", "flac_magic"),
    (0, b"\x7fELF", "binaries", "elf_magic"),
    (0, b"\xcf\xfa\xed\xfe", "binaries", "macho_magic"),
    (0, b"\xca\xfe\xba\xbe", "binaries", "macho_fat_magic"),
    (4, b"ftyp", "audio_video", "mp4_mov_magic"),
)


def sha256_file(path: Path, chunk_size: int = 65536) -> str:
    """Compute hex SHA-256 digest of a file with bounded memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def stable_file_id(rel_path: str) -> str:
    """Return a deterministic short ID for a relative path."""
    return "f_" + hashlib.sha256(rel_path.encode("utf-8")).hexdigest()[:10]


def detect_magic_category(path: Path) -> Tuple[str, str]:
    """Identify high-level category and magic tag from file header bytes."""
    try:
        with path.open("rb") as handle:
            head = handle.read(32)
    except OSError:
        return "unknown", "unreadable"

    if head.startswith(b"RIFF") and len(head) >= 12:
        riff_type = head[8:12]
        if riff_type == b"WEBP":
            return "images", "webp_magic"
        if riff_type in (b"WAVE", b"AVI "):
            return "audio_video", "riff_media_magic"

    for offset, sig, category, tag in MAGIC_SIGNATURES:
        if len(head) >= offset + len(sig) and head[offset:offset + len(sig)] == sig:
            # Keep Office OpenXML extensions (.docx/.xlsx/.pptx) as docs even though ZIP-packed.
            if tag == "zip_magic" and path.suffix.lower() in (".docx", ".xlsx", ".pptx"):
                return "docs", "openxml_zip_magic"
            # HEIC/HEIF/AVIF use ISO BMFF ftyp container just like MP4/MOV.
            if tag == "mp4_mov_magic" and (
                path.suffix.lower() in (".heic", ".heif", ".avif")
                or head[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"avif")
            ):
                return "images", "heic_magic"
            return category, tag

    ext_cat = EXT_CATEGORIES.get(path.suffix.lower())
    if ext_cat:
        return ext_cat, "extension"
    return "unknown", "none"


def scan_directory(
    root: Path,
    excludes: Optional[Iterable[str]] = None,
    top_n: int = 20,
) -> Dict[str, Any]:
    """Scan root deterministically without following symlinks."""
    resolved_root = Path(root).resolve()
    excluded: Set[str] = set(DEFAULT_EXCLUDES if excludes is None else excludes)

    entries: List[Dict[str, Any]] = []
    ext_counts: Counter = Counter()
    cat_counts: Counter = Counter()
    size_buckets: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    inode_buckets: Dict[Tuple[int, int], List[str]] = defaultdict(list)
    total_bytes = 0

    for dirpath, dirnames, filenames in os.walk(str(resolved_root), followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in excluded and not os.path.islink(os.path.join(dirpath, d))
        )
        for name in sorted(filenames):
            if name in excluded:
                continue
            full_path = Path(dirpath) / name
            if os.path.islink(str(full_path)):
                continue
            try:
                stat = full_path.stat()
            except OSError:
                continue

            rel_path = full_path.relative_to(resolved_root).as_posix()
            size = int(stat.st_size)
            ext = full_path.suffix.lower() or "(no ext)"
            category, magic = detect_magic_category(full_path)
            inode_key = (int(stat.st_dev), int(stat.st_ino))

            total_bytes += size
            ext_counts[ext] += 1
            cat_counts[category] += 1
            inode_buckets[inode_key].append(rel_path)

            entry: Dict[str, Any] = {
                "id": stable_file_id(rel_path),
                "path": rel_path,
                "name": name,
                "size": size,
                "ext": ext,
                "category": category,
                "magic": magic,
                "inode": "%d:%d" % inode_key,
                "mtime": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            }
            entries.append(entry)
            size_buckets[size].append(entry)

    hard_links: List[Dict[str, Any]] = []
    for inode_key, paths in sorted(inode_buckets.items()):
        if len(paths) > 1:
            hard_links.append({
                "inode": "%d:%d" % inode_key,
                "paths": sorted(paths),
            })

    # Only hash files where >= 2 distinct inodes share the same byte size.
    duplicates: List[Dict[str, Any]] = []
    for size, candidates in sorted(size_buckets.items(), key=lambda kv: -kv[0]):
        distinct_inodes = {item["inode"] for item in candidates}
        if len(distinct_inodes) < 2:
            continue
        by_hash: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for item in candidates:
            full_path = resolved_root / item["path"]
            try:
                digest = sha256_file(full_path)
            except OSError:
                continue
            item["sha256"] = digest
            by_hash[digest].append(item)

        for file_hash, items in by_hash.items():
            group_inodes = {i["inode"] for i in items}
            if len(group_inodes) > 1:
                duplicates.append({
                    "sha256": file_hash,
                    "size": size,
                    "paths": sorted(i["path"] for i in items),
                })

    largest = sorted(entries, key=lambda item: (-int(item["size"]), str(item["path"])))[:top_n]
    return {
        "root": str(resolved_root),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_files": len(entries),
        "total_bytes": total_bytes,
        "extensions": dict(ext_counts.most_common()),
        "categories": dict(cat_counts.most_common()),
        "largest_files": largest,
        "duplicates": duplicates,
        "hard_links": hard_links,
        "files": entries,
    }
