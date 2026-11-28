"""故事外观读回项目，以及本场「延长」怎么接到下一场。"""
import unittest
from unittest.mock import patch

import config_prompt
import project_manager
from utility.scene_join import extension_value, join_kind, pad_and_fade, slot_extra


class StoryLookTest(unittest.TestCase):
    def test_blank_project_reads_the_story(self):
        item = {
            "id": "s1",
            "language": "zh",
            "narrator": "woman/qin/chinese",
            "visual_style": "写实 (Realistic)",
            "scene_style": "Real",
            "story_style": "故事表演",
            "setting_region": "中国",
            "setting_era": "明朝",
            "project_profile": {"pid": "p1", "setting_region": "", "language": ""},
        }
        cfg = {"pid": "p1", "setting_region": "", "language": ""}
        self.assertTrue(project_manager.apply_story_row_look(item, cfg))
        self.assertEqual(cfg["language"], "zh")
        self.assertEqual(cfg["narrator"], "woman/qin/chinese")
        self.assertEqual(cfg["setting_region"], "中国")
        self.assertEqual(cfg["setting_era"], "明朝")
        self.assertEqual(cfg["story_style"], "story")
        self.assertEqual(cfg["scene_style"], "真实 (Real)")
        self.assertEqual(config_prompt.scene_style_label(cfg["scene_style"]), "Real")

    def test_project_value_stays_when_it_already_has_one(self):
        item = {"setting_region": "中国", "setting_era": "明朝", "visual_style": "写实 (Realistic)"}
        cfg = {"setting_region": "日本", "setting_era": "江户", "visual_style": "油画 (Oil Painting)"}
        self.assertFalse(project_manager.apply_story_row_look(item, cfg))
        self.assertEqual(cfg["setting_region"], "日本")
        self.assertEqual(cfg["setting_era"], "江户")

    def test_saved_scene_style_key_shows_its_label(self):
        self.assertEqual(config_prompt.scene_style_label("真实 (Real)"), "Real")
        self.assertEqual(config_prompt.scene_style_label(""), "(空)")
        self.assertIn(config_prompt.scene_style_label("真实 (Real)"), config_prompt.SCENE_STYLE_LABELS)

    def test_defaults_fill_only_what_is_still_blank(self):
        region = next(iter(config_prompt.SETTING_PLACES))
        era = config_prompt.setting_era_labels(region)[0]
        cfg = {"channel": "demo", "language": "zh", "setting_region": ""}
        with patch.object(project_manager, "channel_pref_get", return_value=""), \
             patch.object(project_manager, "LAST_SETTING_REGION", region), \
             patch.object(project_manager, "LAST_SETTING_ERA", era), \
             patch.object(project_manager, "LAST_VISUAL_STYLE", ""), \
             patch.object(project_manager, "LAST_NARRATOR", ""), \
             patch.object(project_manager, "LAST_STORY_STYLE", ""):
            self.assertTrue(project_manager.apply_look_defaults(cfg))
        self.assertEqual(cfg["language"], "zh")
        self.assertEqual(cfg["setting_region"], region)
        self.assertEqual(cfg["setting_era"], era)
        self.assertTrue(cfg.get("visual_style"))
        self.assertEqual(cfg["story_style"], config_prompt.DEFAULT_STORY_STYLE)


class SceneJoinTest(unittest.TestCase):
    def test_extension_values(self):
        self.assertEqual(join_kind(0), "cut")
        self.assertEqual(join_kind("0"), "cut")
        self.assertEqual(join_kind(0.4), "cut")
        self.assertEqual(join_kind("0.5"), "cut")
        self.assertEqual(join_kind(1), "fade")
        self.assertEqual(join_kind("2"), "hold")
        self.assertEqual(join_kind("2b"), "black")
        self.assertEqual(join_kind("2w"), "white")
        self.assertEqual(join_kind("3"), "hold3")
        self.assertEqual(join_kind("3b"), "black3")
        self.assertEqual(join_kind("3w"), "white3")
        self.assertEqual(pad_and_fade("cut"), (0.0, 0.0))
        self.assertEqual(pad_and_fade("fade"), (1.0, 0.5))
        self.assertEqual(pad_and_fade("hold"), (1.22, 0.5))
        self.assertEqual(pad_and_fade("hold3"), (1.5, 0.5))
        self.assertEqual(pad_and_fade("black"), (0.61, 0.0))
        self.assertEqual(pad_and_fade("black3"), (0.75, 0.0))
        self.assertEqual(slot_extra("hold"), 0.72)
        self.assertEqual(slot_extra("hold3"), 1.0)
        self.assertEqual(slot_extra("fade"), 0.5)
        self.assertEqual(slot_extra("black"), 1.22)
        self.assertEqual(slot_extra("white"), 1.22)
        self.assertEqual(slot_extra("black3"), 1.5)
        self.assertEqual(slot_extra("white3"), 1.5)
        self.assertEqual(slot_extra("cut"), 0.0)
        self.assertEqual(extension_value({}), "2w")
        self.assertEqual(join_kind(extension_value({})), "white")
        self.assertEqual(join_kind(extension_value({"extension": 0})), "cut")


if __name__ == "__main__":
    unittest.main()
