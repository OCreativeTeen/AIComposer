"""这一集现在的 actor 文字，换顺序后必须把蓝爸爸排到聪聪前面。"""
import unittest

import project_manager
from gui.dl.story_actor_panel import apply_cast_order_to_scenes, reorder_scene_actor


LIVE = (
    "man/kids/chinese/聪聪（帽沿整齊,白袍整潔,神情和緩,垂手）"
    "(帽沿整齊,白袍整潔,神情和緩,垂手) | man/mature/chinese/蓝爸爸 | woman/kids/chinese/蓝妹妹"
)


class LiveCastOrderTest(unittest.TestCase):
    def test_live_actor_text_follows_the_cast_list(self):
        cast = project_manager.cast_entries(
            "man/mature/chinese/蓝爸爸 | man/kids/chinese/聪聪 | woman/kids/chinese/蓝妹妹"
        )
        after, mapping = reorder_scene_actor(LIVE, cast)
        self.assertTrue(after.startswith("man/mature/chinese/蓝爸爸"), after)
        self.assertIn("聪聪", after.split("|")[1])
        self.assertEqual(mapping.get(1), 2)
        self.assertEqual(mapping.get(2), 1)

    def test_saved_cast_order_rewrites_the_scene_and_keeps_the_line(self):
        scenes = [{
            "actor": LIVE,
            "speak_action": "<1> 孩子在举哑铃。",
        }]
        changed = apply_cast_order_to_scenes(
            scenes,
            "man/mature/chinese/蓝爸爸 | man/kids/chinese/聪聪 | woman/kids/chinese/蓝妹妹",
        )
        self.assertEqual(changed, 1)
        self.assertTrue(scenes[0]["actor"].startswith("man/mature/chinese/蓝爸爸"))
        self.assertTrue(scenes[0]["speak_action"].startswith("<2>"))


if __name__ == "__main__":
    unittest.main()
