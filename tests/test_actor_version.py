# -*- coding: utf-8 -*-
"""人物肖像版本：故事栏是 0；视频窗口按出场往后编号；分离时已启用的肖像才拷贝。"""
import os
import tempfile
import unittest

from utility import actor_version as av
from utility.content_pdf import actor_portrait_path


def scene(actor, versions=None):
    row = {"actor": actor}
    if versions:
        row[av.VERSION_FIELD] = dict(versions)
    return row


LIN = "woman/mature/chinese/林芳"
CHEN = "man/mature/chinese/陈强"


class AssignTest(unittest.TestCase):
    def test_appearance_order_starts_at_one(self):
        scenes = [
            scene(f"{LIN}（笑意） | {CHEN}"),
            scene(CHEN),
            scene(f"{LIN} | {CHEN}"),
        ]
        self.assertTrue(av.assign_scene_versions(scenes))
        self.assertEqual(av.version_for(scenes[0], LIN), 1)
        self.assertEqual(av.version_for(scenes[0], CHEN), 1)
        self.assertEqual(av.version_for(scenes[1], CHEN), 2)
        self.assertEqual(av.version_for(scenes[2], LIN), 2)
        self.assertEqual(av.version_for(scenes[2], CHEN), 3)
        self.assertFalse(av.assign_scene_versions(scenes))

    def test_existing_numbers_stay_and_new_appearance_appends(self):
        scenes = [
            scene(LIN, {LIN: 4}),
            scene(CHEN, {CHEN: 5}),
            scene(LIN),
        ]
        av.assign_scene_versions(scenes)
        self.assertEqual(av.version_for(scenes[0], LIN), 4)
        self.assertEqual(av.version_for(scenes[2], LIN), 5)

    def test_split_keeps_source_and_copies_only_activated_portrait(self):
        with tempfile.TemporaryDirectory() as folder:
            base = os.path.join(folder, "woman_mature_chinese_林芳.png")
            activated = os.path.join(folder, "woman_mature_chinese_林芳_v4.png")
            open(base, "wb").write(b"base")
            open(activated, "wb").write(b"v4")
            source = scene(f"{LIN} | {CHEN}", {LIN: 4, CHEN: 2})
            scenes = [source, scene(LIN, {LIN: 5})]
            new_scene = scene(f"{LIN} | {CHEN}", {LIN: 4, CHEN: 2})
            av.retarget_scene_versions(scenes, new_scene, copy_from=source, avatar_dir=folder, style="")
            self.assertEqual(av.version_for(source, LIN), 4)
            self.assertEqual(av.version_for(new_scene, LIN), 6)
            self.assertEqual(av.version_for(new_scene, CHEN), 3)
            copied = os.path.join(folder, "woman_mature_chinese_林芳_v6.png")
            self.assertEqual(open(copied, "rb").read(), b"v4")
            self.assertFalse(os.path.exists(os.path.join(folder, "man_mature_chinese_陈强_v3.png")))
            self.assertEqual(actor_portrait_path("person", LIN, folder, "", 6), copied)
            self.assertEqual(actor_portrait_path("person", CHEN, folder, "", 3), "")
            self.assertEqual(actor_portrait_path("person", LIN, folder, "", 0), base)
            self.assertEqual(actor_portrait_path("person", LIN, folder, "", 7), base)

    def test_version_without_file_borrows_nearest_when_base_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            only = os.path.join(folder, "man_mature_chinese_钦差大臣_v1.png")
            open(only, "wb").write(b"v1")
            self.assertEqual(actor_portrait_path("person", "man/mature/chinese/钦差大臣", folder, "", 2), only)
            self.assertEqual(actor_portrait_path("person", "man/mature/chinese/钦差大臣", folder, "", 1), only)
            base = os.path.join(folder, "man_mature_chinese_钦差大臣.png")
            open(base, "wb").write(b"base")
            self.assertEqual(actor_portrait_path("person", "man/mature/chinese/钦差大臣", folder, "", 2), base)


if __name__ == "__main__":
    unittest.main()
