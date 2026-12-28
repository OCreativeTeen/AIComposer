# -*- coding: utf-8 -*-
"""双击 clip 图的预览窗：页面顺延、页面上行。"""
import unittest

from utility.project_ref_images import cascade_clip_paths


class CascadePaths(unittest.TestCase):
    def test_forward_drops_the_last_image(self):
        self.assertEqual(cascade_clip_paths(["a", "b", "c", "d"], True), ["a", "a", "b", "c"])

    def test_up_keeps_the_last_image(self):
        self.assertEqual(cascade_clip_paths(["a", "b", "c", "d"], False), ["b", "c", "d", "d"])

    def test_one_scene_stays(self):
        self.assertEqual(cascade_clip_paths(["a"], True), ["a"])
        self.assertEqual(cascade_clip_paths(["a"], False), ["a"])

    def test_buttons_are_on_the_page_window(self):
        from pathlib import Path

        src = (Path(__file__).resolve().parents[1] / "gui" / "workflow" / "wf_pdf_episode.py").read_text(encoding="utf-8")
        body = src[src.index("def _open_pdf_page_review"):]
        assign = body.index('text="当前页 → 当前场景"')
        forward = body.index('text="页面顺延"')
        upward = body.index('text="页面上行"')
        copy = body.index('text="拷贝到剪贴板"')
        self.assertLess(assign, forward)
        self.assertLess(forward, upward)
        self.assertLess(upward, copy)
        self.assertIn("copy_image_to_clipboard(path", body)


if __name__ == "__main__":
    unittest.main()
