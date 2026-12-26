"""时钟撤销之后，重做把刚才那一步的视频和声音拿回来。"""
import os
import tempfile
import unittest
from unittest import mock

from gui.workflow.wf_tracks import TracksMixin


class _Host(TracksMixin):
    def __init__(self, scenes):
        self.workflow = mock.Mock()
        self.workflow.scenes = scenes
        self.workflow.get_scene_by_index.side_effect = lambda i: scenes[i]
        self.workflow.merge_backup_info.return_value = None
        self.workflow.merge_redo_info.return_value = None
        self.current_scene_index = 0
        self.root = None

    def _scene_id_of(self, scene):
        return scene.get("id")

    def refresh_gui_scenes(self):
        pass


def _touch(folder, name, data=b"clip"):
    path = os.path.join(folder, name)
    with open(path, "wb") as f:
        f.write(data)
    return path


class TrackUndoRedoTest(unittest.TestCase):
    def test_undo_then_redo_restores_the_later_clip(self):
        with tempfile.TemporaryDirectory() as folder:
            old_clip = _touch(folder, "old.mp4", b"old-video")
            new_clip = _touch(folder, "new.mp4", b"new-video")
            old_audio = _touch(folder, "old.wav", b"old-audio")
            new_audio = _touch(folder, "new.wav", b"new-audio")
            scene = {
                "id": 1,
                "clip": new_clip,
                "clip_audio": new_audio,
                "back": old_clip,
                "back_audio": old_audio,
            }
            host = _Host([scene])

            def fake_refresh(scene, media_type, media_postfix, replacement=None, make_replacement_copy=False):
                dest = os.path.join(folder, f"slot_{media_type}{media_postfix}")
                with open(replacement, "rb") as src, open(dest, "wb") as out:
                    out.write(src.read())
                scene[media_type] = dest
                return None, dest

            with mock.patch("gui.workflow.wf_tracks.refresh_scene_media", side_effect=fake_refresh), \
                    mock.patch("gui.workflow.wf_tracks.show_auto_close_popup"), \
                    mock.patch("gui.workflow.wf_tracks.messagebox"):
                host.track_recover()
                with open(scene["clip"], "rb") as f:
                    self.assertEqual(f.read(), b"old-video")
                self.assertTrue(scene.get("fwd"))
                host.track_redo()
                with open(scene["clip"], "rb") as f:
                    self.assertEqual(f.read(), b"new-video")
                with open(scene["clip_audio"], "rb") as f:
                    self.assertEqual(f.read(), b"new-audio")
                self.assertTrue(scene.get("back"))
                self.assertFalse(scene.get("fwd"))


if __name__ == "__main__":
    unittest.main()
