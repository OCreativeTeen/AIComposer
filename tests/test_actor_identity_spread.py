"""人物预览确认后：同一人的性别 / 年龄 / 民族 / 名字同步到其他场景。"""
from __future__ import annotations

import unittest

import project_manager


class SameActorPersonTest(unittest.TestCase):
    def test_named_person_matches_by_name_even_if_age_differs(self):
        self.assertTrue(project_manager.same_actor_person(
            "woman/mature/chinese/阿格",
            "woman/youth/chinese/阿格（低头）",
        ))
        self.assertFalse(project_manager.same_actor_person(
            "woman/mature/chinese/阿格",
            "man/mature/chinese/贾雨村",
        ))

    def test_unnamed_person_matches_the_old_identity(self):
        self.assertTrue(project_manager.same_actor_person(
            "woman/mature/chinese",
            "woman/mature/chinese（坐着）",
        ))
        self.assertFalse(project_manager.same_actor_person(
            "woman/mature/chinese",
            "woman/youth/chinese",
        ))


class ApplyPersonIdentityTest(unittest.TestCase):
    def test_other_scene_keeps_its_own_note(self):
        scene = {
            "actor": "woman/mature/chinese/阿格（站在左侧） | man/youth/chinese/贾雨村",
            "actor_refs": [
                {"role": "person", "body": "woman/mature/chinese/阿格（站在左侧）"},
                {"role": "person", "body": "man/youth/chinese/贾雨村"},
            ],
        }
        self.assertTrue(project_manager.apply_person_identity(
            scene, "woman/mature/chinese/阿格", "woman/youth/chinese/阿格",
        ))
        self.assertEqual(
            scene["actor"],
            "woman/youth/chinese/阿格（站在左侧） | man/youth/chinese/贾雨村",
        )
        self.assertEqual(scene["actor_refs"][0]["body"], "woman/youth/chinese/阿格（站在左侧）")
        self.assertEqual(scene["actor_refs"][1]["body"], "man/youth/chinese/贾雨村")

    def test_name_still_matches_when_another_scene_already_has_a_different_age(self):
        scene = {"actor": "woman/youth/chinese/阿格 | man/mature/chinese/甄士隐"}
        self.assertTrue(project_manager.apply_person_identity(
            scene, "woman/mature/chinese/阿格", "man/youth/chinese/阿格",
        ))
        self.assertIn("man/youth/chinese/阿格", scene["actor"])
        self.assertIn("甄士隐", scene["actor"])

    def test_does_not_overwrite_a_different_person_who_already_has_the_new_identity(self):
        scene = {"actor": "woman/mature/chinese/阿格 | woman/youth/chinese/阿格"}
        self.assertFalse(project_manager.apply_person_identity(
            scene, "woman/mature/chinese/阿格", "woman/youth/chinese/阿格",
        ))
        self.assertEqual(scene["actor"], "woman/mature/chinese/阿格 | woman/youth/chinese/阿格")


class DialogSpreadContractTest(unittest.TestCase):
    def test_confirm_spreads_identity_to_the_episode(self):
        from pathlib import Path

        src = Path(__file__).resolve().parents[1].joinpath("gui/workflow/wf_actors.py").read_text(encoding="utf-8")
        self.assertIn("self._spread_person_identity(opened_id, new_id)", src)
        self.assertIn("apply_person_identity", src)


if __name__ == "__main__":
    unittest.main()
