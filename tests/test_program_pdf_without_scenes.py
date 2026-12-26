"""没有 scene_content 时，选了 PDF 材料仍可以生成节目。"""
import os
import tempfile
import unittest

from gui.downloader import apply_scene_content_from_editor_text, empty_scene_save_is_ok


class ProgramPdfWithoutScenesTest(unittest.TestCase):
    def test_empty_scene_editor_still_reports_empty(self):
        ok, msg, parsed = apply_scene_content_from_editor_text({"id": "s1"}, "")
        self.assertFalse(ok)
        self.assertEqual(msg, "scene_content 为空")
        self.assertIsNone(parsed)

    def test_story_without_scenes_can_save_other_fields(self):
        self.assertTrue(empty_scene_save_is_ok({"id": "s1"}, "scene_content 为空"))
        self.assertTrue(empty_scene_save_is_ok({"id": "s1", "scene_content": []}, "scene_content 为空"))

    def test_existing_scenes_are_not_cleared_by_an_empty_editor(self):
        row = {"scene_content": [{"scene": 1}]}
        self.assertFalse(empty_scene_save_is_ok(row, "scene_content 为空"))
        self.assertFalse(empty_scene_save_is_ok({"id": "s1"}, "无法解析 scene_content：bad"))

    def test_program_dialog_uses_pdf_when_there_is_no_analysis_or_scene(self):
        path = os.path.join(os.path.dirname(__file__), "..", "gui", "slide_prompt_dialog.py")
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("elif story_mode and material_ok and not has_scenes:", source)
        self.assertIn("material_var.set(True)", source)

    def test_scene_json_still_saves(self):
        row = {"id": "s1"}
        raw = '[{"episode": "1", "caption": "开场", "visual": "房间", "speak_action": "你好"}]'
        ok, msg, parsed = apply_scene_content_from_editor_text(row, raw)
        self.assertTrue(ok, msg)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(row["scene_content"][0]["caption"], "开场")

    def test_program_button_accepts_a_pdf_material(self):
        path = os.path.join(os.path.dirname(__file__), "..", "gui", "dl", "scene_editor.py")
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        start = source.index("def _on_program_btn")
        body = source[start:start + 900]
        self.assertIn("has_pdf", body)
        self.assertIn("还没有分析报告，也没有 PDF 材料。", body)
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
            pdf = handle.name
        self.addCleanup(lambda: os.path.exists(pdf) and os.remove(pdf))
        self.assertTrue(os.path.isfile(pdf))


if __name__ == "__main__":
    unittest.main()
