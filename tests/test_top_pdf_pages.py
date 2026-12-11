# -*- coding: utf-8 -*-
"""建项目：故事里最上面那份 PDF 按页序放进场景，多出来的页丢掉，多出来的场不动。"""
import os
import shutil
import tempfile
import unittest

import fitz

import config
import magic_workflow
import project_manager


class TopPdfPages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="top_pdf_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pdf = os.path.join(self.tmp, "top.pdf")
        doc = fitz.open()
        for i in range(5):
            page = doc.new_page()
            page.insert_text((40, 60), f"page {i + 1}")
        doc.save(self.pdf)
        doc.close()
        self._cfg = project_manager.PROJECT_CONFIG
        self._find = project_manager.find_project_topic_list_row
        self._media = config.get_media_path
        config.get_media_path = lambda pid: self.tmp
        project_manager.find_project_topic_list_row = lambda cfg: ("", -1, None)

    def tearDown(self):
        project_manager.PROJECT_CONFIG = self._cfg
        project_manager.find_project_topic_list_row = self._find
        config.get_media_path = self._media

    def _run(self, scene_count: int) -> list:
        project_manager.PROJECT_CONFIG = {"slide": [self.pdf]}
        host = magic_workflow.MagicWorkflow.__new__(magic_workflow.MagicWorkflow)
        host.pid = "top_pdf"
        host.scenes = [{} for _ in range(scene_count)]
        magic_workflow.MagicWorkflow._apply_top_pdf_pages_to_scenes(host)
        return host.scenes

    def test_extra_pages_are_left_out(self):
        scenes = self._run(3)
        pages = [s["ref_images"][0]["page"] for s in scenes]
        self.assertEqual(pages, [1, 2, 3])

    def test_extra_scenes_stay_without_a_page(self):
        scenes = self._run(7)
        self.assertEqual([s["ref_images"][0]["page"] for s in scenes[:5]], [1, 2, 3, 4, 5])
        self.assertTrue(all("ref_images" not in s for s in scenes[5:]))

    def test_no_pdf_leaves_scenes_alone(self):
        project_manager.PROJECT_CONFIG = {}
        host = magic_workflow.MagicWorkflow.__new__(magic_workflow.MagicWorkflow)
        host.pid = "top_pdf"
        host.scenes = [{"caption": "a"}]
        self.assertEqual(magic_workflow.MagicWorkflow._apply_top_pdf_pages_to_scenes(host), 0)
        self.assertEqual(host.scenes, [{"caption": "a"}])


if __name__ == "__main__":
    unittest.main()
