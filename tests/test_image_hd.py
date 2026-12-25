"""场图的分辨率修复标记：故事图 / 拖入 / 粘贴算已修好；视频抽帧先修再放；生视频前没标记的再修。"""
import os
import tempfile
import unittest
from pathlib import Path

from utility import image_hd as hd


class ImageHdFlagTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="imghd_")
        self.cover = os.path.join(self.tmp, "cover.webp")
        Path(self.cover).write_bytes(b"COVER")

    def tearDown(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_marked_file_stops_counting_after_the_path_changes(self):
        scene = {"id": 1}
        for slot in hd.HD_SLOTS:
            path = os.path.join(self.tmp, slot + ".webp")
            Path(path).write_bytes(b"COVER")
            scene[slot] = path
        hd.mark_slots_hd(scene, hd.HD_SLOTS)
        for slot in hd.HD_SLOTS:
            self.assertTrue(hd.image_is_hd(scene, slot), slot)
        scene["clip_image"] = os.path.join(self.tmp, "other.webp")
        Path(scene["clip_image"]).write_bytes(b"NEW")
        self.assertFalse(hd.image_is_hd(scene, "clip_image"))
        self.assertTrue(hd.image_is_hd(scene, "clip_image_last"))

    def test_swap_keeps_the_mark_on_the_file_even_through_a_frame_slot(self):
        clip = os.path.join(self.tmp, "clip.webp")
        frame = os.path.join(self.tmp, "frame.webp")
        Path(clip).write_bytes(b"CLIP")
        Path(frame).write_bytes(b"FRAME")
        scene = {"clip_image": clip, "narration_image": frame}
        hd.mark_image_hd(scene, "clip_image", clip)
        hd.swap_hd_marks(scene, "clip_image", "narration_image")
        scene["clip_image"], scene["narration_image"] = frame, clip
        self.assertFalse(hd.image_is_hd(scene, "clip_image"))
        hd.swap_hd_marks(scene, "narration_image", "clip_image")
        scene["narration_image"], scene["clip_image"] = scene["clip_image"], scene["narration_image"]
        self.assertTrue(hd.image_is_hd(scene, "clip_image"))

    def test_dropped_image_is_marked_without_restore(self):
        scene = {"id": 2, "clip_image": self.cover}
        hd.mark_image_hd(scene, "clip_image", self.cover)
        self.assertTrue(hd.image_is_hd(scene, "clip_image"))

    def test_none_mode_still_restores_with_qwen(self):
        # 2026-12-08: 增强修复一律 SeedVR2；旧的 moss / qn 也读成 seedvr2
        self.assertEqual(hd.restore_mode({"video_prompt": {"last_frame_enhance": "none"}}), "seedvr2")
        self.assertEqual(hd.restore_mode({"video_prompt": {"last_frame_enhance": "moss"}}), "seedvr2")
        self.assertEqual(hd.restore_mode({"video_prompt": {"last_frame_enhance": "qn"}}), "seedvr2")

    def test_video_frame_is_restored_before_it_counts(self):
        raw = os.path.join(self.tmp, "frame.webp")
        Path(raw).write_bytes(b"RAW")
        better = os.path.join(self.tmp, "better.webp")
        Path(better).write_bytes(b"HD")
        out, enhanced, _note = hd.prepare_video_frame(raw, enhancer=lambda _p: (better, True, "ok"))
        self.assertTrue(enhanced)
        self.assertEqual(Path(out).read_bytes(), b"HD")
        out2, enhanced2, _note = hd.prepare_video_frame(raw, enhancer=lambda _p: (_p, False, "down"))
        self.assertFalse(enhanced2)
        self.assertEqual(out2, raw)

    def test_video_gen_restores_unmarked_slot_and_skips_marked(self):
        scene = {"id": 3, "clip_image": self.cover}
        hd.mark_image_hd(scene, "clip_image", self.cover)
        calls = []

        def enhancer(path):
            calls.append(path)
            out = os.path.join(self.tmp, "fixed.webp")
            Path(out).write_bytes(b"FIXED")
            return out, True, "ok"

        def writer(scene, slot, path):
            dest = os.path.join(self.tmp, slot + ".webp")
            Path(dest).write_bytes(Path(path).read_bytes())
            scene[slot] = dest
            return dest

        first = hd.ensure_slot_hd(scene, "clip_image", writer=writer, enhancer=enhancer)
        self.assertEqual(calls, [])
        self.assertEqual(first, scene["clip_image"])

        scene["clip_image_last"] = raw = os.path.join(self.tmp, "low.webp")
        Path(raw).write_bytes(b"LOW")
        got = hd.ensure_slot_hd(scene, "clip_image_last", writer=writer, enhancer=enhancer)
        self.assertEqual(Path(got).read_bytes(), b"FIXED")
        self.assertTrue(hd.image_is_hd(scene, "clip_image_last"))
        hd.ensure_slot_hd(scene, "clip_image_last", writer=writer, enhancer=enhancer)
        self.assertEqual(len(calls), 1)

    def test_cover_mark_no_longer_blocks_repair(self):
        scene = {"id": 4, "cover_origin": "cover", "zero_image_last": self.cover}
        calls = []

        def writer(scene, slot, path):
            calls.append(path)
            scene[slot] = path
            return path

        got = hd.ensure_slot_hd(
            scene, "zero_image_last",
            writer=writer,
            enhancer=lambda p: (p, True, "ok"),
        )
        self.assertEqual(got, self.cover)
        self.assertEqual(calls, [self.cover])

    def test_chained_video_tail_is_restored_before_deep_video(self):
        scene = {
            "id": 5,
            "cover_origin": "cover",
            "zero_image_last": self.cover,
            "zero_image_last_chain": "clip",
        }
        calls = []

        def enhancer(path):
            calls.append(path)
            out = os.path.join(self.tmp, "tailhd.webp")
            Path(out).write_bytes(b"TAILHD")
            return out, True, "ok"

        def writer(scene, slot, path):
            dest = os.path.join(self.tmp, "written.webp")
            Path(dest).write_bytes(Path(path).read_bytes())
            scene[slot] = dest
            return dest

        got = hd.ensure_slot_hd(scene, "zero_image_last", writer=writer, enhancer=enhancer)
        self.assertEqual(calls, [self.cover])
        self.assertEqual(Path(got).read_bytes(), b"TAILHD")
        self.assertTrue(hd.image_is_hd(scene, "zero_image_last"))


if __name__ == "__main__":
    unittest.main()
