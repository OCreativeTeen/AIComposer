"""图片修改「交给 LLM 的图 = 不选」：不送场景图，按本场内容新生成；有肖像才附肖像。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import config_prompt as cp  # noqa: E402
from utility.portrait_refs import number_portrait_only_rows, portrait_reference_lines  # noqa: E402


SCENE = {
    "visual": "灯下两人对坐。",
    "speak_action": "<1> 那盏灯灭了。",
    "actor": "man/mature/chinese/贾雨村",
}


class FreshPicturePromptTest(unittest.TestCase):
    def test_generates_instead_of_editing(self):
        rows = [{"role": "person", "name": "man/mature/chinese/贾雨村", "pos": 1, "image_no": 1, "look": ""}]
        prompt, _neg = cp.build_picture_content_edit_prompt(
            SCENE, rows, content_mode="keep", visual_style="写实 (Realistic)",
            use_visual=True, use_speak_action=True, use_actor=True, fresh=True,
        )
        self.assertIn("NEW PICTURE", prompt)
        self.assertIn("no scene image", prompt.lower())
        self.assertIn("灯下两人对坐", prompt)
        self.assertIn("那盏灯灭了", prompt)
        self.assertIn("Image 1 is the portrait", prompt)
        self.assertIn("not a scene to edit", prompt)
        self.assertNotIn("Redraw Image 1", prompt)

    def test_portrait_lines_say_generate(self):
        rows = [{"role": "person", "name": "man/mature/chinese/贾雨村", "image_no": 1, "portrait": "a.png"}]
        lines = "\n".join(portrait_reference_lines(rows, generate=True))
        self.assertIn("这些附带的图都是人物肖像", lines)
        self.assertIn("生成一张新图", lines)
        self.assertIn("图1 是", lines)
        self.assertNotIn("只修改图1", lines)

    def test_portraits_number_from_one_when_there_is_no_scene_image(self):
        rows, refs = number_portrait_only_rows([
            {"image": "a.png", "name": "甲"},
            {"image": "", "name": "乙"},
        ])
        self.assertEqual(refs, ["a.png"])
        self.assertEqual(rows[0]["image_no"], 1)
        self.assertEqual(rows[1]["image_no"], 0)
        self.assertEqual(rows[1]["image"], "")

    def test_modify_uses_the_preview_selection_instead_of_the_picker(self):
        src = Path(ROOT, "gui", "picture_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertIn('elif mode == "modify":', src)
        self.assertIn("get_selected_slot", src)
        self.assertIn('"target_slot": chosen_image() if mode == "modify" else ""', src)
        self.assertNotIn('allow_none=(mode == "modify")', src)
        self.assertIn("number_portrait_only_rows", src)
        flows = Path(ROOT, "gui", "workflow", "wf_prompt_flows.py").read_text(encoding="utf-8")
        self.assertIn("_replace_scene_slot_from_pil", flows)
