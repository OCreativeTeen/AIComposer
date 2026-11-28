"""每一场批处理勾选：没写过默认勾着，false 才跳过。"""
import unittest

from utility.scene_batch import is_marked, set_marked


class SceneBatchTest(unittest.TestCase):
    def test_missing_is_checked(self):
        self.assertTrue(is_marked({}))
        self.assertTrue(is_marked({"batch": True}))
        self.assertFalse(is_marked({"batch": False}))
        self.assertFalse(is_marked(None))

    def test_set_only_when_it_changes(self):
        scene = {}
        self.assertFalse(set_marked(scene, True))
        self.assertNotIn("batch", scene)
        self.assertTrue(set_marked(scene, False))
        self.assertFalse(scene["batch"])
        self.assertFalse(set_marked(scene, False))
        self.assertTrue(set_marked(scene, True))
        self.assertTrue(scene["batch"])


if __name__ == "__main__":
    unittest.main()
