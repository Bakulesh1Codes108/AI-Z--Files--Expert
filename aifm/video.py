"""Fast video scene segmentation and local motion/physics analysis."""

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from aifm.algo_classifier import algo_motion_between_frames
from aifm.vlm import classify_image

PTS_TIME_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")


def parse_scene_timestamps(stderr_text: str) -> List[float]:
    """Extract sorted unique scene-change timestamps from ffmpeg showinfo logs."""
    seen = []
    for m in PTS_TIME_RE.finditer(stderr_text or ""):
        val = round(float(m.group(1)), 3)
        if not seen or val > seen[-1]:
            seen.append(val)
    return seen


def compute_motion_profile(duration_sec: float, scene_count: int) -> str:
    """Classify overall motion cadence from scene cuts per minute."""
    if duration_sec <= 0.0:
        return "unknown"
    cuts_per_min = (float(scene_count) / float(duration_sec)) * 60.0
    if cuts_per_min <= 3.0:
        return "calm"
    if cuts_per_min <= 10.0:
        return "moderate_motion"
    return "high_action"


def _probe_video(path: Path) -> Dict[str, Any]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v", "quiet",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        data = json.loads(proc.stdout)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _parse_fps(rate_str: str) -> float:
    if not rate_str or "/" not in rate_str:
        try:
            return round(float(rate_str), 2)
        except Exception:
            return 0.0
    num, den = rate_str.split("/", 1)
    try:
        d = float(den)
        return round(float(num) / d, 2) if d else 0.0
    except Exception:
        return 0.0


def _try_local_video_hook(path: Path, hook: Any) -> Optional[Dict[str, Any]]:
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
            timeout=30,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        parsed = json.loads(proc.stdout.strip())
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def analyze_video(
    path: Path,
    sha256: str,
    cache_dir: Path,
    policy: Optional[Dict[str, Any]] = None,
    use_vlm: bool = True,
) -> Dict[str, Any]:
    """Inspect video streams, extract capped scene keyframes, and summarize motion/content."""
    cfg = policy or {}
    max_kf = max(1, int(cfg.get("max_keyframes", 8)))
    threshold = float(cfg.get("scene_threshold", 0.3))

    probe = _probe_video(path)
    fmt = probe.get("format") or {}
    streams = probe.get("streams") or []
    vstream = next((s for s in streams if s.get("codec_type") == "video"), {})

    try:
        duration = round(float(fmt.get("duration") or vstream.get("duration") or 0.0), 2)
    except Exception:
        duration = 0.0

    width = vstream.get("width")
    height = vstream.get("height")
    resolution = "%sx%s" % (width, height) if width and height else ""
    codec = str(vstream.get("codec_name") or "")
    fps = _parse_fps(str(vstream.get("r_frame_rate") or ""))

    scenes: List[Dict[str, Any]] = []
    tags: List[str] = []
    nsfw_risk = False
    scene_timestamps: List[float] = []

    hook_res = _try_local_video_hook(path, cfg.get("local_video_hook")) if use_vlm else None
    if hook_res:
        tags = [str(t).strip().lower() for t in (hook_res.get("tags") or []) if str(t).strip()]
        nsfw_risk = bool(hook_res.get("nsfw_risk", False))
        scenes = list(hook_res.get("scenes") or [])
        motion = str(hook_res.get("motion_profile") or compute_motion_profile(duration, len(scenes)))
        desc = str(hook_res.get("description") or "").strip()
        return {
            "duration_sec": duration,
            "resolution": resolution,
            "codec": codec,
            "fps": fps,
            "scenes": scenes,
            "motion_profile": motion,
            "description": desc or ("Video (%s, %ss, %s)" % (resolution or "unknown", duration, motion)),
            "tags": sorted(set(tags)),
            "nsfw_risk": nsfw_risk,
        }

    algo_motion = "unknown"
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and use_vlm:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            out_pattern = str(tmp_dir / "frame_%03d.jpg")
            vf = "select='gt(scene\\,%.2f)',showinfo,scale=384:-1" % threshold
            try:
                proc = subprocess.run(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-i", str(path),
                        "-vf", vf,
                        "-vsync", "vfr",
                        "-frames:v", str(max_kf),
                        out_pattern,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    universal_newlines=True,
                    timeout=20,
                    check=False,
                )
                scene_timestamps = parse_scene_timestamps(proc.stderr or "")
            except Exception:
                scene_timestamps = []

            frames = sorted(tmp_dir.glob("frame_*.jpg"))[:max_kf]
            # If a single continuous shot had zero hard cuts, sample first frame cleanly.
            if not frames:
                try:
                    subprocess.run(
                        [
                            ffmpeg, "-hide_banner", "-y", "-i", str(path),
                            "-frames:v", "1", "-vf", "scale=384:-1",
                            str(tmp_dir / "frame_001.jpg"),
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10,
                        check=False,
                    )
                    frames = sorted(tmp_dir.glob("frame_*.jpg"))[:1]
                    if frames and not scene_timestamps:
                        scene_timestamps = [0.0]
                except Exception:
                    frames = []

            seen_tags = set()
            for idx, frame in enumerate(frames):
                kf_sha = ("%s:kf%d" % (sha256, idx)) if sha256 else ""
                cls = classify_image(frame, kf_sha, cache_dir, policy=cfg)
                if cls.get("nsfw_risk"):
                    nsfw_risk = True
                for lbl in cls.get("labels") or []:
                    seen_tags.add(lbl)
                ts = scene_timestamps[idx] if idx < len(scene_timestamps) else float(idx)
                scenes.append({
                    "time_sec": ts,
                    "labels": cls.get("labels") or [],
                    "summary": cls.get("description") or "",
                })
            tags = sorted(seen_tags)
            algo_motion = algo_motion_between_frames(frames) if len(frames) >= 2 else "unknown"

    motion_profile = compute_motion_profile(duration, len(scene_timestamps) or len(scenes))
    if motion_profile == "unknown" and algo_motion != "unknown":
        motion_profile = algo_motion
    parts = ["Video file"]
    if resolution:
        parts.append(resolution)
    if duration > 0:
        parts.append("%.1fs" % duration)
    if codec:
        parts.append(codec)
    if motion_profile != "unknown":
        parts.append("motion=%s" % motion_profile)
    if tags:
        parts.append("scenes: " + ", ".join(tags[:6]))

    return {
        "duration_sec": duration,
        "resolution": resolution,
        "codec": codec,
        "fps": fps,
        "scenes": scenes,
        "motion_profile": motion_profile,
        "description": "; ".join(parts),
        "tags": tags,
        "nsfw_risk": nsfw_risk,
    }
