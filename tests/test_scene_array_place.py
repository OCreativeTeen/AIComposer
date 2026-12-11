# -*- coding: utf-8 -*-
"""scene_content 编辑框：数组一共多少条，光标在第几条。"""
import unittest

from utility.scene_json import scene_array_index, scene_array_place_label, top_level_array_spans


SAMPLE = """[
  {
    "caption": "第一场",
    "visual": "花括号 { 不算 }"
  },
  {
    "caption": "第二场"
  },
  {"caption": "第三场"}
]
"""


class ArrayPlace(unittest.TestCase):
    def test_counts_objects_and_ignores_braces_inside_strings(self):
        self.assertEqual(len(top_level_array_spans(SAMPLE)), 3)

    def test_cursor_inside_second_object(self):
        offset = SAMPLE.index("第二场")
        self.assertEqual(scene_array_place_label(SAMPLE, offset), "共 3 条 · 当前第 2 条")

    def test_cursor_on_first_brace_is_the_first_element(self):
        offset = SAMPLE.index("{")
        self.assertEqual(scene_array_place_label(SAMPLE, offset), "共 3 条 · 当前第 1 条")

    def test_gap_between_elements(self):
        end = top_level_array_spans(SAMPLE)[0][1]
        self.assertIn("第 1 条和第 2 条之间", scene_array_place_label(SAMPLE, end))

    def test_before_the_first_element_only_shows_the_total(self):
        self.assertEqual(scene_array_place_label(SAMPLE, 0), "共 3 条")

    def test_after_the_closing_bracket(self):
        self.assertEqual(scene_array_place_label(SAMPLE, len(SAMPLE) - 1), "共 3 条 · 在最后一条之后")

    def test_unclosed_last_element_still_counts(self):
        text = '[\n  {"a": 1},\n  {"b": 2'
        offset = text.rindex("{")
        self.assertEqual(scene_array_place_label(text, offset), "共 2 条 · 当前第 2 条")

    def test_empty_and_not_an_array(self):
        self.assertEqual(scene_array_place_label("", 0), "共 0 条")
        self.assertEqual(scene_array_place_label("[]", 1), "共 0 条")
        self.assertEqual(scene_array_place_label('{"a": 1}', 2), "还不是 JSON 数组")

    def test_index_is_zero_unless_the_cursor_is_inside_an_element(self):
        self.assertEqual(scene_array_index(SAMPLE, SAMPLE.index("第二场")), 2)
        end = top_level_array_spans(SAMPLE)[0][1]
        self.assertEqual(scene_array_index(SAMPLE, end), 0)
        self.assertEqual(scene_array_index(SAMPLE, 0), 0)
        self.assertEqual(scene_array_index("", 0), 0)


if __name__ == "__main__":
    unittest.main()
