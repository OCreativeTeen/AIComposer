"""成片发布：原画质放在 _final_original，日常用压小的 _final，临时成片删掉。"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
from utility.final_publish import (
    copy_final_original,
    encode_small_final,
    publish_original_and_small,
    publish_video_kbps,
)

ROOT = Path(__file__).resolve().parents[1]


class PublishBitrateTest(unittest.TestCase):
    def test_target_is_about_one_fifth(self):
        # 730312142 字节、358.23 秒，大约 16.3 Mbps。五分之一再扣掉声音，大约 3.1 Mbps。
        kbps = publish_video_kbps(730312142, 358.23)
        self.assertGreaterEqual(kbps, 2800)
        self.assertLessEqual(kbps, 3400)

    def test_short_clip_keeps_a_floor(self):
        self.assertEqual(publish_video_kbps(2_000_000, 10), 1500)


class PublishFilesTest(unittest.TestCase):
    def test_paths_keep_original_beside_small_final(self):
        self.assertTrue(config.publish_final_video_path("p1").endswith("p1_final.mp4"))
        self.assertTrue(config.publish_final_original_path("p1").endswith("p1_final_original.mp4"))

    def test_finalize_copies_original_then_clears_temp(self):
        src = (ROOT / "magic_workflow.py").read_text(encoding="utf-8")
        body = src[src.index("    def finalize_video"):src.index("    def _segment_slots")]
        self.assertIn("publish_original_and_small", body)
        self.assertNotIn("os.replace(video_temp, final_video_path)", body)
        self.assertIn("config.clear_temp_files()", body)
        self.assertNotIn("原画质成片留在临时目录", body)

    def test_copy_writes_the_original_file(self):
        with tempfile.TemporaryDirectory() as folder:
            src = os.path.join(folder, "temp.mp4")
            dest = os.path.join(folder, "p1_final_original.mp4")
            with open(src, "wb") as fh:
                fh.write(b"original-bytes")
            copy_final_original(src, dest)
            with open(dest, "rb") as fh:
                self.assertEqual(fh.read(), b"original-bytes")

    def test_small_final_is_smaller_than_the_source(self):
        if not shutil_which("ffmpeg") or not shutil_which("ffprobe"):
            self.skipTest("没有 ffmpeg")
        with tempfile.TemporaryDirectory() as folder:
            src = os.path.join(folder, "big.mp4")
            dest = os.path.join(folder, "p1_final.mp4")
            made = subprocess.run(
                ["ffmpeg", "-y", "-v", "error",
                 "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=24:duration=2",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                 "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "8000k",
                 "-c:a", "aac", "-b:a", "192k", src],
                capture_output=True, text=True,
            )
            if made.returncode != 0 or not os.path.isfile(src):
                self.skipTest("做不出测试片")
            encode_small_final(src, dest, nvenc=False)
            self.assertTrue(os.path.isfile(src))
            self.assertLess(os.path.getsize(dest), os.path.getsize(src))

    def test_publish_writes_both_files(self):
        with tempfile.TemporaryDirectory() as folder:
            src = os.path.join(folder, "temp.mp4")
            with open(src, "wb") as fh:
                fh.write(b"source")
            original = os.path.join(folder, "p9_final_original.mp4")
            small = os.path.join(folder, "p9_final.mp4")
            def fake_encode(source, dest, nvenc=False):
                with open(dest, "wb") as fh:
                    fh.write(b"small")
                return dest

            with mock.patch("config.publish_final_original_path", return_value=original), \
                    mock.patch("config.publish_final_video_path", return_value=small), \
                    mock.patch("utility.final_publish.encode_small_final", side_effect=fake_encode):
                out_original, out_small = publish_original_and_small(src, "p9")
            self.assertEqual(out_original, original)
            self.assertEqual(out_small, small)
            self.assertFalse(os.path.isfile(src))
            with open(original, "rb") as fh:
                self.assertEqual(fh.read(), b"source")


def shutil_which(name: str):
    from shutil import which
    return which(name)


if __name__ == "__main__":
    unittest.main()
