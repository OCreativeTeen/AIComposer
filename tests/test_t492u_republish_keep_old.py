"""t492u (MWCA-17): 「已发布过 YouTube」→「重新发布（保留旧视频）」。

所有 YouTube 调用都是 mock，不联网：保留旧视频时绝不调用 delete，上传照常，
新 id 成为当前 published_youtube_video_id，旧 id 进 previous_youtube_ids。"""
import importlib
import sys
import unittest
from unittest import mock

# 别的测试会往 sys.modules 塞 project_manager / gui.* 的假模块；这里在隔离的 sys.modules 里重新导入真模块，
# 测完整体还原（mock.patch.dict），不影响其它测试。
_ROOTS = {"project_manager", "magic_workflow", "config", "config_prompt", "config_channel", "gui", "utility"}
_mods = None
magic_workflow = project_manager = wf = choice_dialog = youtube_dl = title_suggest = None


def setUpModule():
    global _mods, magic_workflow, project_manager, wf, choice_dialog, youtube_dl, title_suggest
    _mods = mock.patch.dict(sys.modules)
    _mods.start()
    for name in list(sys.modules):
        if name.split(".")[0] in _ROOTS:
            sys.modules.pop(name, None)
    magic_workflow = importlib.import_module("magic_workflow")
    project_manager = importlib.import_module("project_manager")
    wf = importlib.import_module("gui.workflow.wf_finalize_publish")
    choice_dialog = importlib.import_module("gui.choice_dialog")
    youtube_dl = importlib.import_module("gui.dl.youtube_dl")
    title_suggest = importlib.import_module("gui.project_title_suggest")


def tearDownModule():
    if _mods is not None:
        _mods.stop()

OLD = "OLDvid12345"
NEW = "NEWvid67890"
KEEP_LABEL = "重新发布（保留旧视频）"


class _FakeWorkflow:
    language = "zh"
    title = "测试项目"
    channel = "chan"
    pid = "P1"
    scenes = []

    def __init__(self):
        self.upload_calls = []

    def upload_video_file(self, title_slug, **kw):
        self.upload_calls.append((title_slug, kw))
        return {"video_id": NEW, "summary": "desc", "final_video_path": "x.mp4", "title": title_slug}

    def finish_video_upload(self, up, publish_at=None, **kw):
        return magic_workflow.MagicWorkflow.finish_video_upload(self, up, publish_at, **kw)


class _FakeGUIBase:
    def __init__(self):
        self.root = None
        self.workflow = _FakeWorkflow()
        self.llm_api_local = mock.Mock()
        self.shown = []

    def _run_upload_with_progress(self, work, done, title=""):
        done(work(None, None))

    def _show_publish_result(self, mode, tg_lines):
        self.shown.append(mode)


class RepublishKeepOldTest(unittest.TestCase):
    def setUp(self):
        self.pc = {
            "published_youtube_video_id": OLD,
            "youtube_scheduled_publish_at": "2026-12-01T10:00:00",
            "video_title": "测试项目",
        }
        self.row = {
            "published_youtube_video_id": OLD,
            "published_youtube_url": f"https://www.youtube.com/watch?v={OLD}",
            "published_youtube_title": "旧标题",
            "published_youtube_at": "2026-11-29 18:00",
        }
        self.row_writes = []

        def _save_row(cfg, updates):
            self.row_writes.append(dict(updates))
            self.row.update(updates)
            return True, "list.json", ""

        self.delete = mock.Mock(name="delete_youtube_video")
        self.token = mock.Mock(name="youtube_from_saved_token", return_value=mock.Mock())
        self.choice = mock.Mock(return_value=(KEEP_LABEL, "republish_keep"))
        self.yesno = mock.Mock(return_value=True)
        flow = {"title": "新标题", "description": "desc", "mode": "unlisted", "publish_at": None}
        patches = [
            mock.patch.object(project_manager, "PROJECT_CONFIG", self.pc),
            mock.patch.object(project_manager, "load_video_detail_row_for_config", lambda _c: self.row),
            mock.patch.object(project_manager, "save_list_row_fields_for_config", _save_row),
            mock.patch.object(wf, "save_project_config", mock.Mock()),
            mock.patch.object(magic_workflow, "save_project_config", mock.Mock()),
            mock.patch.object(youtube_dl, "delete_youtube_video", self.delete),
            mock.patch.object(youtube_dl, "youtube_from_saved_token", self.token),
            mock.patch.object(choice_dialog, "askchoice", self.choice),
            mock.patch.object(title_suggest, "ask_project_title", mock.Mock(side_effect=RuntimeError("no gui"))),
            mock.patch.object(wf.messagebox, "askyesno", self.yesno),
            mock.patch.object(wf.messagebox, "showerror", mock.Mock()),
            mock.patch.object(wf.messagebox, "showinfo", mock.Mock()),
            mock.patch.object(wf.messagebox, "showwarning", mock.Mock()),
            mock.patch.object(wf, "ask_publish_metadata_then_schedule", mock.Mock(return_value=flow)),
            mock.patch.object(wf, "scene_content_list_for_publish", mock.Mock(return_value=[])),
            mock.patch.object(wf.config, "get_channel_config", lambda _c: {"channel_name": "频道"}),
            mock.patch.object(wf.config, "read_transcript_text_from_video_detail", lambda _r: ""),
            mock.patch.object(wf.config, "chinese_convert", lambda t, _l: t),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        gui_cls = type("_FakeGUI", (_FakeGUIBase, wf.FinalizePublishMixin), {})
        self.gui = gui_cls()

    def test_dialog_lists_keep_old_between_delete_and_cancel(self):
        self.gui.publish_video()
        args, _kw = self.choice.call_args
        self.assertEqual(args[0], "已发布过 YouTube")
        self.assertEqual(
            [v for v, _l in args[1]], ["adjust", "republish", "republish_keep"]
        )
        self.assertEqual(args[1][2][1], KEEP_LABEL)

    def test_keep_old_never_deletes_and_uploads(self):
        self.gui.publish_video()
        self.delete.assert_not_called()
        self.token.assert_not_called()
        self.assertEqual(len(self.gui.workflow.upload_calls), 1)
        self.assertEqual(self.gui.shown, ["unlisted"])

    def test_ids_recorded(self):
        self.gui.publish_video()
        self.assertEqual(self.pc["published_youtube_video_id"], NEW)
        self.assertEqual(self.pc["previous_youtube_ids"], [OLD])
        det = self.pc["previous_youtube_videos"]
        self.assertEqual(len(det), 1)
        self.assertEqual(det[0]["id"], OLD)
        self.assertEqual(det[0]["url"], f"https://www.youtube.com/watch?v={OLD}")
        self.assertEqual(det[0]["title"], "旧标题")
        self.assertEqual(det[0]["at"], "2026-11-29 18:00")
        self.assertEqual(det[0]["scheduled_publish_at"], "2026-12-01T10:00:00")
        self.assertEqual(det[0]["replaced_by"], NEW)
        self.assertEqual(self.row["published_youtube_video_id"], NEW)
        self.assertEqual(self.row["published_youtube_url"], f"https://www.youtube.com/watch?v={NEW}")
        self.assertEqual(self.row["previous_youtube_ids"], [OLD])

    def test_second_keep_old_appends_history(self):
        self.gui.publish_video()
        newer = "NEWER000001"
        self.gui.workflow.upload_video_file = lambda t, **kw: {
            "video_id": newer, "summary": "", "final_video_path": "x.mp4", "title": t}
        self.gui.publish_video()
        self.assertEqual(self.pc["previous_youtube_ids"], [OLD, NEW])
        self.assertEqual(self.pc["published_youtube_video_id"], newer)
        self.assertEqual([d["id"] for d in self.pc["previous_youtube_videos"]], [OLD, NEW])
        self.delete.assert_not_called()

    def test_cancel_confirm_does_nothing(self):
        self.yesno.return_value = False
        self.gui.publish_video()
        self.assertEqual(self.gui.workflow.upload_calls, [])
        self.assertEqual(self.pc["published_youtube_video_id"], OLD)
        self.assertNotIn("previous_youtube_ids", self.pc)
        self.delete.assert_not_called()

    def test_upload_failure_keeps_old_as_current(self):
        def _boom(*_a, **_k):
            raise RuntimeError("quotaExceeded")
        self.gui.workflow.upload_video_file = _boom
        with self.assertRaises(RuntimeError):
            self.gui.publish_video()
        self.assertEqual(self.pc["published_youtube_video_id"], OLD)
        self.assertNotIn("previous_youtube_ids", self.pc)
        self.delete.assert_not_called()

    def test_delete_republish_still_deletes(self):
        self.choice.return_value = ("重新发布（删除旧视频后重新上传）", "republish")
        self.gui.publish_video()
        self.delete.assert_called_once()
        self.assertEqual(self.delete.call_args[0][1], OLD)
        self.assertEqual(self.pc["published_youtube_video_id"], NEW)
        self.assertNotIn("previous_youtube_ids", self.pc)

    def test_dialog_cancel(self):
        self.choice.return_value = None
        self.gui.publish_video()
        self.assertEqual(self.gui.workflow.upload_calls, [])
        self.delete.assert_not_called()

    def test_remember_same_id_noop_and_dedupe(self):
        self.assertEqual(self.gui._remember_previous_youtube(OLD, new_id=OLD), [])
        self.gui._remember_previous_youtube(OLD, new_id=NEW)
        self.gui._remember_previous_youtube(OLD, new_id=NEW)
        self.assertEqual(self.pc["previous_youtube_ids"], [OLD])
        self.assertEqual(len(self.pc["previous_youtube_videos"]), 1)


if __name__ == "__main__":
    unittest.main()
