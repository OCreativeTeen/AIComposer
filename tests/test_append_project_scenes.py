# -*- coding: utf-8 -*-
"""打开项目：预览场景接到已有项目结尾。PDF 一页一场写页图，其他来源用默认图。"""
import filecmp
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import config
import project_manager


def _scene(caption, episode="1", **extra):
    item = {"caption": caption, "visual": caption + " 的画面", "speak_action": "说一句", "episode": episode}
    item.update(extra)
    return item


class AppendPreviewScenes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="append_scenes_")
        self.scenes_path = os.path.join(self.tmp, "scenes.json")
        self.media = os.path.join(self.tmp, "media")
        os.makedirs(self.media)
        self.default_image = os.path.join(self.tmp, "default.png")
        with open(self.default_image, "wb") as handle:
            handle.write(b"\x89PNG\r\n\x1a\ndefault-image")
        existing = [_scene("原来的一场", episode="2", id=10000, clip_image=self.default_image)]
        with open(self.scenes_path, "w", encoding="utf-8") as handle:
            json.dump(existing, handle)
        self.patches = [
            mock.patch.object(config, "get_scenes_path", lambda pid: self.scenes_path),
            mock.patch.object(config, "get_media_path", lambda pid, channel=None: self.media),
        ]
        for patch in self.patches:
            patch.start()
        self.old_pid = project_manager.pid

    def tearDown(self):
        project_manager.pid = self.old_pid
        for patch in self.patches:
            patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _saved(self):
        with open(self.scenes_path, encoding="utf-8") as handle:
            return json.load(handle)

    def test_text_scenes_append_with_the_default_image(self):
        from utility.append_project_scenes import append_preview_scenes

        incoming = [_scene("新的一场", episode="1", ref_images=[{"path": self.default_image}])]
        info = append_preview_scenes("pid-text", incoming, video_detail={"scene_source": "text"})
        saved = self._saved()
        self.assertEqual(info["added"], 1)
        self.assertEqual(len(saved), 2)
        added = saved[1]
        self.assertEqual(added["episode"], "2")
        self.assertEqual(added["id"], 10100)
        self.assertNotIn("ref_images", added)
        self.assertTrue(os.path.isfile(added["clip_image"]))
        self.assertTrue(filecmp.cmp(added["clip_image"], self.default_image, shallow=False))
        self.assertEqual(saved[0]["caption"], "原来的一场")

    def test_pdf_page_mode_writes_the_page_as_clip(self):
        import fitz

        from utility.append_project_scenes import append_preview_scenes

        pdf_path = os.path.join(self.tmp, "pages.pdf")
        doc = fitz.open()
        doc.new_page(width=200, height=200)
        doc.save(pdf_path)
        doc.close()
        info = append_preview_scenes(
            "pid-pdf",
            [_scene("新的一页")],
            video_detail={
                "scene_source": "pdf",
                "scene_source_path": pdf_path,
                "scene_pdf_mode": "page",
            },
        )
        added = self._saved()[1]
        self.assertEqual(info["pdf_images"], 1)
        self.assertTrue(os.path.isfile(added["clip_image"]))
        self.assertFalse(filecmp.cmp(added["clip_image"], self.default_image, shallow=False))
        self.assertTrue(added.get("ref_images"))
        self.assertEqual(added.get("episode_page"), 1)

    def test_current_page_selection_wins_over_the_old_generation_range(self):
        import fitz

        from utility.append_project_scenes import append_preview_scenes
        from utility.pdf_range import RANGES_KEY

        pdf_path = os.path.join(self.tmp, "later.pdf")
        doc = fitz.open()
        doc.new_page(width=120, height=80)
        doc.save(pdf_path)
        doc.close()
        info = append_preview_scenes(
            "pid-later",
            [_scene("后面这一场")],
            video_detail={
                "scene_source": "pdf",
                "scene_source_path": pdf_path,
                "scene_pdf_mode": "page",
                "scene_source_range": {"start": 1, "end": 5, "pages": 1},
                RANGES_KEY: {pdf_path: {"start": 1, "end": 1, "pages": 1, "size": os.path.getsize(pdf_path)}},
            },
        )
        added = self._saved()[1]
        self.assertEqual(info["pdf_images"], 1)
        self.assertEqual(added.get("episode_page"), 1)
        self.assertFalse(filecmp.cmp(added["clip_image"], self.default_image, shallow=False))

    def test_mismatched_page_count_does_not_copy_the_previous_clip(self):
        import fitz

        from utility.append_project_scenes import append_preview_scenes

        pdf_path = os.path.join(self.tmp, "one.pdf")
        doc = fitz.open()
        doc.new_page(width=80, height=80)
        doc.save(pdf_path)
        doc.close()
        before = self._saved()
        with self.assertRaises(RuntimeError) as caught:
            append_preview_scenes(
                "pid-mismatch",
                [_scene("甲"), _scene("乙")],
                video_detail={"scene_source": "pdf", "scene_source_path": pdf_path, "scene_pdf_mode": "page"},
            )
        self.assertIn("没有去拷贝上一场的图", str(caught.exception))
        self.assertEqual(self._saved(), before)


if __name__ == "__main__":
    unittest.main()
