"""scenes.json：内容没变不写；备份只循环留 10 个。"""
import os
import tempfile
import time
import unittest

import magic_workflow as mw


class SceneJsonBackupTest(unittest.TestCase):
    def test_unchanged_text_does_not_write_or_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "scenes.json")
            mw.save_scenes_text(path, '[{"id": 1}]\n')
            stamp = os.path.getmtime(path)
            time.sleep(0.05)
            self.assertTrue(mw.save_scenes_text(path, '[{"id": 1}]'))
            self.assertEqual(os.path.getmtime(path), stamp)
            self.assertEqual(os.listdir(folder), ["scenes.json"])

    def test_change_fills_slots_then_overwrites_the_oldest(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "scenes.json")
            mw.save_scenes_text(path, "v0")
            for i in range(1, 11):
                mw.save_scenes_text(path, f"v{i}")
                time.sleep(0.02)
            names = {n for n in os.listdir(folder) if n.endswith(".bak")}
            self.assertEqual(names, {f"scenes.json.{i}.bak" for i in range(1, 11)})
            with open(f"{path}.1.bak", encoding="utf-8") as f:
                self.assertEqual(f.read(), "v0")
            mw.save_scenes_text(path, "v11")
            with open(f"{path}.1.bak", encoding="utf-8") as f:
                self.assertEqual(f.read(), "v10")
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "v11")
            self.assertEqual(
                {n for n in os.listdir(folder) if n.endswith(".bak")},
                {f"scenes.json.{i}.bak" for i in range(1, 11)},
            )

    def test_next_slot_is_the_oldest_when_full(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "scenes.json")
            for slot in range(1, 11):
                bak = f"{path}.{slot}.bak"
                with open(bak, "w", encoding="utf-8") as f:
                    f.write(str(slot))
                os.utime(bak, (slot, slot))
            self.assertEqual(mw.next_scene_backup_slot(path), 1)
            os.utime(f"{path}.1.bak", (100, 100))
            self.assertEqual(mw.next_scene_backup_slot(path), 2)


if __name__ == "__main__":
    unittest.main()
