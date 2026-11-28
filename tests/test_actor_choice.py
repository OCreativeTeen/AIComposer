"""图片修改 / 生视频：人物按人勾选，没有肖像的不送。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utility.actor_pick import (  # noqa: E402
    actor_choice_rows, block_all_actors, keys_to_keep, scene_keeping_actors,
)

ACTOR = "woman/youth/chinese/英莲 | man/youth/chinese/贾雨村 | H woman/mature/chinese/封氏"


def _scene():
    return {
        "actor": ACTOR,
        "speak_action": "<1> 等等 <2> 我不走 <3> 留下",
    }


class ActorChoiceTest(unittest.TestCase):
    def test_lists_each_person_and_marks_missing_portrait(self):
        rows = actor_choice_rows(_scene(), portrait_positions={1, 3})
        self.assertEqual([row["pos"] for row in rows], [1, 2, 3])
        self.assertEqual([row["has_portrait"] for row in rows], [True, False, True])
        self.assertIn("英莲", rows[0]["label"])
        self.assertIn("无肖像", rows[1]["label"])
        self.assertIn("讲员", rows[2]["label"])
        self.assertTrue(rows[2]["label"].startswith("3 "))

    def test_unchecked_person_is_dropped_and_speech_renumbered(self):
        rows = actor_choice_rows(_scene(), portrait_positions={1, 2, 3})
        keep = [row["key"] for row in rows if row["pos"] != 2]
        out = scene_keeping_actors(_scene(), rows, keep)
        self.assertNotIn("贾雨村", out["actor"])
        self.assertIn("英莲", out["actor"])
        self.assertIn("封氏", out["actor"])
        self.assertNotIn("<3>", out["speak_action"])
        self.assertIn("<1>", out["speak_action"])
        self.assertIn("<2>", out["speak_action"])
        self.assertIn("我不走", out["speak_action"])
        self.assertEqual(_scene()["actor"], ACTOR)

    def test_other_scene_person_stays_when_not_seen_here(self):
        rows = actor_choice_rows(_scene(), portrait_positions={1, 3})
        known = [row["key"] for row in rows]
        chosen = [row["key"] for row in rows if row["pos"] == 1]
        later = actor_choice_rows(
            {"actor": "woman/youth/chinese/王夫人 | man/youth/chinese/贾雨村"},
            portrait_positions={1, 2},
        )
        kept = keys_to_keep(later, known, chosen)
        self.assertIn(later[0]["key"], kept)
        self.assertNotIn(later[1]["key"], kept)

    def test_clearing_every_checkbox_blocks_later_scenes(self):
        rows = actor_choice_rows(_scene(), portrait_positions={1, 3})
        self.assertTrue(block_all_actors(rows, []))
        self.assertEqual(keys_to_keep(rows, [row["key"] for row in rows], [], block_all=True), [])

    def test_everyone_kept_does_not_rewrite_the_scene(self):
        scene = _scene()
        rows = actor_choice_rows(scene, portrait_positions={1, 2, 3})
        out = scene_keeping_actors(scene, rows, [row["key"] for row in rows])
        self.assertIs(out, scene)


if __name__ == "__main__":
    unittest.main()
