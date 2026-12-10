"""Static read-only cybersecurity checks for spoofed binaries, archives, macros, and payloads."""

import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List

EXEC_EXTS = frozenset({".exe", ".dll", ".sh", ".bash", ".zsh", ".command", ".bat", ".ps1", ".app", ".dmg", ".pkg", ".vbs", ".scr", ".msi"})
NON_EXEC_EXTS = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".pdf", ".txt", ".md", ".csv", ".json", ".mp4", ".mov", ".zip", ".docx", ".xlsx"})
TEXT_SCAN_EXTS = frozenset({".txt", ".md", ".markdown", ".sh", ".bash", ".zsh", ".py", ".js", ".ts", ".ps1", ".bat", ".command", ".html", ".svg", ".json", ".yaml", ".yml"})

HIDDEN_UNICODE_RE = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]"
)
PAYLOAD_RE = re.compile(
    r"((?:curl|wget)\s+[^|\n]*\|\s*(?:ba)?sh|base64\s+(?:-d|--decode|-D)\s*\|\s*(?:ba)?sh|\beval\s*\(\s*atob\s*\(|powershell\s+[^\n]*-enc)",
    re.I,
)
EXEC_MAGIC = (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def scan_file_security(
    path: Path,
    rel_path: str,
    category: str,
    zip_ratio_limit: float = 100.0,
) -> Dict[str, Any]:
    """Perform read-only static security inspection on a file."""
    flags: List[str] = []
    high = False
    medium = False
    name = Path(rel_path).name
    suffixes = [s.lower() for s in Path(name).suffixes]
    ext = suffixes[-1] if suffixes else ""

    if len(suffixes) >= 2 and ext in EXEC_EXTS and suffixes[-2] in NON_EXEC_EXTS:
        flags.append("double_extension")
        high = True

    try:
        with path.open("rb") as h:
            head = h.read(64)
        file_size = path.stat().st_size
    except OSError:
        return {"threat_level": "none", "security_flags": [], "security_notice": ""}

    if ext in NON_EXEC_EXTS:
        if any(head.startswith(m) for m in EXEC_MAGIC) or head.startswith(b"MZ") or head.startswith(b"#!"):
            flags.append("extension_spoof")
            high = True

    if ext in (".zip", ".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm") and head.startswith(b"PK"):
        try:
            with zipfile.ZipFile(str(path), "r") as zf:
                total_uncomp = 0
                for info in zf.infolist():
                    member = info.filename
                    if member.startswith(("/", "\\")) or ".." in Path(member).parts:
                        flags.append("zip_slip_traversal")
                        high = True
                    if member.lower().endswith("vbaproject.bin"):
                        flags.append("office_vba_macro")
                        medium = True
                    total_uncomp += int(info.file_size)
                ratio = float(total_uncomp) / float(max(1, file_size))
                if ratio > zip_ratio_limit or total_uncomp > 2 * 1024 * 1024 * 1024:
                    flags.append("zip_bomb_risk")
                    high = True
        except Exception:
            pass

    if ext in TEXT_SCAN_EXTS or head.startswith(b"#!"):
        try:
            text = path.read_bytes()[:65536].decode("utf-8", errors="replace")
            if HIDDEN_UNICODE_RE.search(text):
                flags.append("hidden_unicode_stego")
                high = True
            if PAYLOAD_RE.search(text):
                flags.append("suspicious_payload_pattern")
                high = True
        except OSError:
            pass

    uniq_flags = sorted(set(flags))
    level = "high" if high else ("medium" if medium else "none")
    notice = ""
    if uniq_flags:
        notice = "Security %s risk (%s) — do not open/execute without inspection." % (
            level.upper(),
            ", ".join(uniq_flags),
        )
    return {
        "threat_level": level,
        "security_flags": uniq_flags,
        "security_notice": notice,
    }
