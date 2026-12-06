"""有场景 JSON 时项目名只从场景起；没有场景才用摘要或分析报告。"""
import unittest

from gui.project_title_suggest import title_material

SCENE = {"caption": "第1集 · 馮淵初見", "visual": "明代江夏府邸臨水花廳，馮淵立於欄杆旁。", "speak_action": "馮淵說完這句。"}
SUMMARY = "這是紅樓夢裡關於善惡和因果的長摘要，不該蓋過場景。"
REPORT = "分析報告講的是人情網絡和道德餘溫。"


class TitleMaterialTest(unittest.TestCase):
    def test_scenes_win_over_summary_and_report(self):
        text, kind = title_material([SCENE], SUMMARY, REPORT)
        self.assertEqual(kind, "scenes")
        self.assertIn("馮淵初見", text)
        self.assertIn("臨水花廳", text)
        self.assertIn("馮淵說完這句", text)
        self.assertNotIn("道德餘溫", text)
        self.assertNotIn("因果", text)
        self.assertNotIn("摘要", text)

    def test_no_scenes_uses_summary_then_report(self):
        text, kind = title_material([], SUMMARY, REPORT)
        self.assertEqual(kind, "fallback")
        self.assertIn("因果", text)
        self.assertIn("道德餘溫", text)

    def test_empty_scene_objects_fall_back(self):
        text, kind = title_material([{"episode": "1"}], summary="", source_text=REPORT)
        self.assertEqual(kind, "fallback")
        self.assertIn("人情網絡", text)

    def test_nothing_to_name_from(self):
        self.assertEqual(title_material([], "", ""), ("", ""))


if __name__ == "__main__":
    unittest.main()
