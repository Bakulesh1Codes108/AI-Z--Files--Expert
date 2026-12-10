import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aifm.video import analyze_video, compute_motion_profile, parse_scene_timestamps


class TestVideo(unittest.TestCase):
    def test_parses_scene_timestamps_and_motion_profile(self):
        stderr_log = (
            "[Parsed_showinfo_1 @ 0x1] n:   0 pts:  1200 pts_time:1.250000 fmt:yuv420p\n"
            "[Parsed_showinfo_1 @ 0x1] n:   1 pts: 15000 pts_time:15.500000 fmt:yuv420p\n"
            "[Parsed_showinfo_1 @ 0x1] n:   2 pts: 30000 pts_time:31.000000 fmt:yuv420p\n"
        )
        ts = parse_scene_timestamps(stderr_log)
        self.assertEqual(ts, [1.25, 15.5, 31.0])
        self.assertEqual(compute_motion_profile(duration_sec=120.0, scene_count=2), "calm")
        self.assertEqual(compute_motion_profile(duration_sec=60.0, scene_count=6), "moderate_motion")
        self.assertEqual(compute_motion_profile(duration_sec=30.0, scene_count=12), "high_action")

    def test_caps_keyframes_cleans_temp_and_aggregates_vlm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vid = root / "tank.mp4"
            vid.write_bytes(b"\x00\x00\x00\x18ftypmp42")
            cache_dir = root / ".aifm"

            ffprobe_out = json.dumps({
                "format": {"duration": "24.0"},
                "streams": [{"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080, "r_frame_rate": "30/1"}],
            })
            scene_stderr = "\n".join(
                "[Parsed_showinfo_1] n:%d pts_time:%.2f" % (i, i * 1.5) for i in range(15)
            )

            def fake_which(name):
                return "/usr/local/bin/" + name if name in ("ffprobe", "ffmpeg") else None

            def fake_run(cmd, **kwargs):
                exe = Path(cmd[0]).name
                m = mock.Mock(returncode=0, stdout="", stderr="")
                if exe == "ffprobe":
                    m.stdout = ffprobe_out
                elif exe == "ffmpeg":
                    m.stderr = scene_stderr
                    # Create dummy extracted keyframes in temp output pattern
                    out_pattern = cmd[-1]
                    out_dir = Path(out_pattern).parent
                    for idx in range(1, 16):
                        (out_dir / ("frame_%03d.jpg" % idx)).write_bytes(b"\xff\xd8\xff\xe0")
                return m

            vlm_calls = []

            def fake_classify(frame_path, sha, cdir, policy=None):
                vlm_calls.append(frame_path)
                return {
                    "labels": ["shrimp", "aquarium"],
                    "description": "Shrimp swimming near moss",
                    "nsfw_risk": False,
                    "backend": "mock",
                }

            with mock.patch("aifm.video.shutil.which", side_effect=fake_which), \
                 mock.patch("aifm.video.subprocess.run", side_effect=fake_run), \
                 mock.patch("aifm.video.classify_image", side_effect=fake_classify):
                res = analyze_video(
                    vid, "vidhash1", cache_dir, {"max_keyframes": 8, "vlm_enabled": True}, use_vlm=True
                )

            self.assertEqual(res["duration_sec"], 24.0)
            self.assertEqual(res["resolution"], "1920x1080")
            self.assertEqual(res["codec"], "h264")
            self.assertEqual(len(vlm_calls), 8)
            self.assertFalse(vlm_calls[0].parent.exists())
            self.assertIn("shrimp", res["tags"])
            self.assertIn("high_action", res["motion_profile"])

    def test_graceful_fallback_when_ffmpeg_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vid = root / "clip.mov"
            vid.write_bytes(b"\x00\x00\x00\x14ftypqt  ")
            with mock.patch("aifm.video.shutil.which", return_value=None):
                res = analyze_video(vid, "h2", root / ".aifm", {}, use_vlm=False)
            self.assertEqual(res["duration_sec"], 0.0)
            self.assertEqual(res["motion_profile"], "unknown")
            self.assertIn("Video file", res["description"])


if __name__ == "__main__":
    unittest.main()
