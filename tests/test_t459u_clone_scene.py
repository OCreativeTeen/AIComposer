"""t459u: 场景分合「克隆本场」：深拷贝插在后面、新 id、媒体另存新文件、选中新场景。"""
from __future__ import annotations

import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utility import scene_clone as sc  # noqa: E402


class _Media:
    """仿 project_manager.refresh_scene_media：<槽位>_<id>_<n>.<ext>，拷一份新文件。"""

    def __init__(self, folder):
        self.folder = folder
        self.n = 0

    def path(self, scene, key, ext):
        self.n += 1
        return os.path.join(self.folder, f"{key}_{scene.get('id')}_{self.n}{ext}")

    def make(self, scene, key, ext, data):
        p = self.path(scene, key, ext)
        Path(p).write_bytes(data)
        scene[key] = p
        return p

    def refresh(self, scene, key, ext, src, copy_it=False):
        old = scene.get(key)
        scene[key] = self.path(scene, key, ext)
        Path(scene[key]).write_bytes(Path(src).read_bytes())
        return old, scene[key]


class CloneSceneTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.m = _Media(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def _scenes(self):
        a = {"id": 5, "speak_action": "<1>你好。(点头)", "actor": "人物1: 甲", "speaking_timing": {"sections": [1]},
             "nested": {"x": [1, 2]}}
        self.m.make(a, "clip", ".mp4", b"v5")
        self.m.make(a, "clip_audio", ".wav", b"a5")
        self.m.make(a, "clip_image", ".webp", b"i5")
        self.m.make(a, "clip_left", ".mp4", b"l5")
        a["bgm"] = os.path.join(self.td.name, "shared_music.mp3")
        Path(a["bgm"]).write_bytes(b"m")
        return [{"id": 3}, a, {"id": 7}, {"id": 6}]

    def _copy(self, dup, src):
        for key in ("clip", "clip_audio", "clip_image"):
            self.m.refresh(dup, key, os.path.splitext(src[key])[1], src[key], True)
        sc.copy_other_scene_media(src, dup, refresh=self.m.refresh)

    def test_clone_inserted_after_with_fresh_id_and_deep_copy(self):
        scenes = self._scenes()
        src = scenes[1]
        before = {k: v for k, v in src.items()}
        dup = sc.clone_scene_at(scenes, 1, first_id=6, copy_media=self._copy)
        self.assertIs(scenes[2], dup)
        self.assertIs(scenes[1], src)
        self.assertEqual([s["id"] for s in scenes], [3, 5, 8, 7, 6])  # 6、7 已有 → 8
        self.assertEqual(src, before)  # 原场景一个字段都没变
        for key in ("speak_action", "actor", "speaking_timing", "nested", "bgm"):
            self.assertEqual(dup[key], src[key])
        self.assertIsNot(dup["nested"], src["nested"])
        dup["nested"]["x"].append(3)
        self.assertEqual(src["nested"]["x"], [1, 2])

    def test_media_files_are_independent(self):
        scenes = self._scenes()
        src = scenes[1]
        dup = sc.clone_scene_at(scenes, 1, first_id=6, copy_media=self._copy)
        for key in ("clip", "clip_audio", "clip_image", "clip_left"):
            self.assertNotEqual(dup[key], src[key], key)
            self.assertTrue(os.path.basename(dup[key]).startswith(f"{key}_{dup['id']}_"), key)
            self.assertEqual(Path(dup[key]).read_bytes(), Path(src[key]).read_bytes(), key)
            Path(dup[key]).write_bytes(b"changed")
            self.assertNotEqual(Path(src[key]).read_bytes(), b"changed", key)
        self.assertEqual(dup["bgm"], src["bgm"])  # 不是这一场自己的文件（共用的音乐）不另存

    def test_bad_index_and_failure_leave_scenes_unchanged(self):
        scenes = self._scenes()
        self.assertIsNone(sc.clone_scene_at(scenes, 9))
        self.assertIsNone(sc.clone_scene_at(scenes, -1))

        def boom(dup, src):
            self._copy(dup, src)
            raise RuntimeError("disk full")

        files = set(os.listdir(self.td.name))
        with self.assertRaises(RuntimeError):
            sc.clone_scene_at(scenes, 1, first_id=6, copy_media=boom)
        self.assertEqual(len(scenes), 4)
        self.assertEqual(set(os.listdir(self.td.name)), files)  # 新另存的文件已删，原文件都在

    def test_retarget_called_and_ids(self):
        scenes = self._scenes()
        seen = []
        sc.clone_scene_at(scenes, 0, retarget=lambda d, s: seen.append((d["id"], s["id"])))
        self.assertEqual(seen, [(8, 3)])
        self.assertEqual(sc.fresh_scene_id([{"id": 1}, {"id": 2}], 2), 3)
        self.assertEqual(sc.fresh_scene_id([]), 1)


class CloneButtonTest(unittest.TestCase):
    SRC = Path(ROOT, "gui/workflow/wf_scene_structure.py").read_text(encoding="utf-8")

    def test_button_right_under_delete(self):
        # t465u: 场景分合并进场变换的「场景增删」，克隆本场在删除本场上面，紧挨着。
        self.assertIn('("clone", "克隆本场"),\n                ("delete", "删除本场"),', self.SRC)

    def _method(self, name, ns):
        tree = ast.parse(self.SRC)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                code = ast.Module(body=[node], type_ignores=[])
                exec(compile(code, "wf_scene_structure.py", "exec"), ns)
                return ns[name]
        raise AssertionError(name)

    def test_clone_selects_new_scene_and_saves(self):
        calls = []

        class WF:
            scenes = [{"id": 1}, {"id": 2}, {"id": 3}]

            def clone_scene(self, i):
                calls.append(("clone", i))
                dup = {"id": 9}
                self.scenes.insert(i + 1, dup)
                return dup

            def save_scenes_to_json(self):
                calls.append(("save",))

        class Box:
            def showinfo(self, *a, **k):
                calls.append(("info",) + a)

            def showerror(self, *a, **k):
                calls.append(("error",) + a)

        ns = {"messagebox": Box(), "show_auto_close_popup": lambda *a, **k: calls.append(("popup", a[2]))}
        fn = self._method("_clone_current_scene", ns)

        class Self:
            root = None
            workflow = WF()
            current_scene_index = 1

            def update_current_scene(self):
                calls.append(("update",))

            def _cancel_scene_debounce_timer(self):
                pass

            def _refresh_gui_scenes_impl(self):
                calls.append(("refresh", self.current_scene_index))

        s = Self()
        fn(s)
        self.assertEqual(s.current_scene_index, 2)
        self.assertEqual(s.workflow.scenes[2]["id"], 9)
        self.assertEqual([c[0] for c in calls], ["update", "clone", "save", "refresh", "popup"])
        self.assertEqual(calls[1], ("clone", 1))
        self.assertEqual(calls[3], ("refresh", 2))

    def test_workflow_clone_uses_full_copy(self):
        mw = Path(ROOT, "magic_workflow.py").read_text(encoding="utf-8")
        body = mw.split("def clone_scene(self, index: int):", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("self.copy_inserted_scene_media(dup, src, bridge=False)", body)
        self.assertIn("copy_other_scene_media(src, dup)", body)
        self.assertIn("retarget=self._retarget_actor_versions", body)
        self.assertIn("first_id=self.max_id(source) + 1", body)


if __name__ == "__main__":
    unittest.main()
