"""上面人物栏换顺序后，每一场 actor 也按同一顺序排。"""
import unittest

import project_manager
from gui.dl.story_actor_panel import reorder_scene_actor


def cast_key(row):
    if row.get("role") == "host":
        return ("host", "")
    base = project_manager.split_actor_motion((row.get("body") or "").strip())[0]
    return ("person", base.strip().lower())


class StoryCastOrderTest(unittest.TestCase):
    def test_scene_actor_keys_match_the_cast_list(self):
        cast = project_manager.cast_entries(
            "man/mature/chinese/蓝爸爸 | man/kids/chinese/聪聪 | woman/mature/chinese"
        )
        scene = "man/kids/chinese/聪聪(帽沿整齊,白袍整潔,神情和緩,垂手) | man/mature/chinese/蓝爸爸 | woman/mature/chinese"
        segs = []
        for seg in [part.strip() for part in scene.split("|") if part.strip()]:
            parsed = project_manager.actor_entries(
                seg, project_manager.CAST_MAX_PRESENT, project_manager.CAST_MAX_PEOPLE
            )
            self.assertTrue(parsed, seg)
            segs.append(parsed[0])
        rank = {cast_key(row): index for index, row in enumerate(cast)}
        order = sorted(range(len(segs)), key=lambda n: (rank.get(cast_key(segs[n]), 100), n))
        missing = [cast_key(row) for row in segs if cast_key(row) not in rank]
        self.assertEqual(missing, [])
        self.assertEqual(order, [1, 0, 2])

    def test_reorder_moves_scene_actor_and_keeps_the_speaker(self):
        cast = project_manager.cast_entries(
            "man/mature/chinese/蓝爸爸 | man/kids/chinese/聪聪 | woman/mature/chinese"
        )
        scene = "man/kids/chinese/聪聪(帽沿整齊,白袍整潔,神情和緩,垂手) | man/mature/chinese/蓝爸爸 | woman/mature/chinese"
        after, mapping = reorder_scene_actor(scene, cast)
        self.assertEqual(
            after,
            "man/mature/chinese/蓝爸爸 | man/kids/chinese/聪聪(帽沿整齊,白袍整潔,神情和緩,垂手) | woman/mature/chinese",
        )
        self.assertEqual(mapping[1], 2)
        self.assertEqual(mapping[2], 1)
        spoken = project_manager.remap_speaker_marks("<1> 孩子在举哑铃。", mapping)
        self.assertTrue(spoken.startswith("<2>"))


if __name__ == "__main__":
    unittest.main()
