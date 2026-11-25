"""音频转录：本集和全部都从当前这场起，前面的场不做。"""
import unittest

from gui.workflow.wf_clip_audio import scenes_from_anchor


def _scene(sid, episode):
    return {"id": sid, "episode": episode}


class TranscribeScopeTest(unittest.TestCase):
    def test_episode_and_all_start_at_current(self):
        a, b, c, d = _scene(1, "1"), _scene(2, "1"), _scene(3, "2"), _scene(4, "2")
        episode = [a, b]
        everything = [a, b, c, d]
        self.assertEqual([s["id"] for s in scenes_from_anchor(episode, b)], [2])
        self.assertEqual([s["id"] for s in scenes_from_anchor(everything, b)], [2, 3, 4])
        self.assertEqual([s["id"] for s in scenes_from_anchor(everything, a)], [1, 2, 3, 4])

    def test_missing_anchor_is_only_itself(self):
        a, b = _scene(1, "1"), _scene(2, "1")
        other = _scene(9, "1")
        self.assertEqual(scenes_from_anchor([a, b], other), [other])
        self.assertEqual(scenes_from_anchor([], a), [a])


if __name__ == "__main__":
    unittest.main()
