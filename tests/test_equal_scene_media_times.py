"""新建项目时，用场景最后一场的结束时间对上音频或视频；对不上就让用户选，再按场数等分。"""
import ast
import os
import pathlib
import tempfile
import textwrap
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _method(name, ns):
    src = _src("magic_workflow.py")
    node = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
    return ns[name]


class SceneMediaMatchTest(unittest.TestCase):
    def test_complete_times_pick_the_file_whose_length_matches_last_end(self):
        from utility.scene_media_match import choose_media_for_scenes

        scenes = [
            {"start": 0, "end": 10},
            {"start": 10, "end": 27.3},
        ]
        files = [
            {"path": "a.mp3", "kind": "audio", "name": "a.mp3", "duration": 90.0},
            {"path": "b.mp4", "kind": "video", "name": "b.mp4", "duration": 27.28},
        ]
        chosen = choose_media_for_scenes(scenes, files)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["path"], "b.mp4")

    def test_missing_start_or_end_asks_the_user(self):
        from utility.scene_media_match import choose_media_for_scenes

        files = [{"path": "a.mp3", "kind": "audio", "name": "a.mp3", "duration": 100.0}]
        self.assertIsNone(choose_media_for_scenes([{"caption": "a"}, {"start": 0, "end": 10}], files))
        self.assertIsNone(choose_media_for_scenes([{"start": 0}, {"start": 10, "end": 20}], files))

    def test_length_mismatch_asks_the_user(self):
        from utility.scene_media_match import choose_media_for_scenes

        scenes = [{"start": 0, "end": 12}, {"start": 12, "end": 24}]
        files = [{"path": "a.mp3", "kind": "audio", "name": "a.mp3", "duration": 100.0}]
        self.assertIsNone(choose_media_for_scenes(scenes, files))

    def test_two_files_with_the_same_length_ask_the_user(self):
        from utility.scene_media_match import choose_media_for_scenes

        scenes = [{"start": 0, "end": 50}, {"start": 50, "end": 100}]
        files = [
            {"path": "a.mp3", "kind": "audio", "name": "a.mp3", "duration": 100.0},
            {"path": "b.mp4", "kind": "video", "name": "b.mp4", "duration": 100.2},
        ]
        self.assertIsNone(choose_media_for_scenes(scenes, files))

    def test_ten_scenes_split_evenly(self):
        from utility.scene_media_match import equal_split_scenes

        scenes = [{"caption": str(i)} for i in range(10)]
        self.assertTrue(equal_split_scenes(scenes, 100.0))
        self.assertEqual(scenes[0]["start"], 0.0)
        self.assertEqual(scenes[0]["end"], 10.0)
        self.assertEqual(scenes[9]["start"], 90.0)
        self.assertEqual(scenes[9]["end"], 100.0)
        for i in range(9):
            self.assertEqual(scenes[i]["end"], scenes[i + 1]["start"])

    def test_story_media_files_lists_audio_and_video(self):
        from utility.scene_media_match import story_media_files

        with tempfile.TemporaryDirectory() as folder:
            audio = os.path.join(folder, "song.mp3")
            video = os.path.join(folder, "clip.mp4")
            text = os.path.join(folder, "note.txt")
            for path in (audio, video, text):
                with open(path, "wb") as fh:
                    fh.write(b"x")
            row = {
                "media": audio,
                "audio_overview": [audio],
                "video_overview": [video],
                "scene_source_path": text,
            }
            with mock.patch("utility.scene_media_match.probe_duration", side_effect=lambda p: 12.5 if p.endswith(".mp3") else 40.0):
                files = story_media_files(row)
        kinds = {(item["kind"], item["name"]) for item in files}
        self.assertEqual(kinds, {("audio", "song.mp3"), ("video", "clip.mp4")})


class WorkflowSceneMediaTest(unittest.TestCase):
    def test_equal_split_helper_still_writes_start_and_end(self):
        scenes = [{"caption": str(i)} for i in range(10)]
        wf = types.SimpleNamespace(
            scenes=scenes,
            ffmpeg_processor=types.SimpleNamespace(get_duration=lambda _m: 100.0),
            ffmpeg_audio_processor=types.SimpleNamespace(get_duration=lambda _m: 100.0),
            _original_media_path=lambda: "song.mp3",
            _scene_time_seconds=lambda v: None if v is None or v == "" else float(v),
        )
        assign = _method("_assign_equal_scene_times_from_media", {})
        self.assertTrue(assign(wf, scenes))
        self.assertEqual(scenes[0]["start"], 0.0)
        self.assertEqual(scenes[9]["end"], 100.0)

    def test_new_project_uses_chosen_media_and_splits_when_asked(self):
        src = _src("magic_workflow.py")
        chosen = src.index("chosen = self._project_scene_media_path()")
        split = src.index("self._assign_equal_scene_times_from_media(scenes_now)", chosen)
        cut = src.index("self._apply_item_media_as_scene_clips()", split)
        self.assertLess(chosen, split)
        self.assertLess(split, cut)
        self.assertIn('cfg.get("scene_media_equal_split")', src[chosen:cut])
        self.assertNotIn("if self._row_media_path() and scenes_now and self._scenes_have_no_media_times", src)

    def test_create_project_asks_when_times_do_not_match(self):
        dlg = _src("gui/dl/channel_videos_dialog.py")
        ask = dlg.index("ask_scene_media(")
        create = dlg.index("create_project_with_initial_raw(", ask)
        self.assertLess(ask, create)
        self.assertIn('selected_config["scene_media_path"]', dlg)
        self.assertIn('selected_config["scene_media_equal_split"]', dlg)
        pick = _src("gui/dl/scene_media_pick_dialog.py")
        self.assertIn("ttk.Button(body, text=label", pick)

    def test_profile_keeps_chosen_media(self):
        src = _src("project_manager.py")
        keys = src[src.index("PROJECT_PROFILE_STORAGE_KEYS"):src.index("LIST_ITEM_TOP_PROJECT_KEYS")]
        self.assertIn('"scene_media_path"', keys)
        self.assertIn('"scene_media_equal_split"', keys)


if __name__ == "__main__":
    unittest.main()
