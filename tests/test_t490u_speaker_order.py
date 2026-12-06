# -*- coding: utf-8 -*-
"""t490u (MWCA-15 跟进)：t489u 之后第 17 场第 2、3 句仍像一个人连着说。
查下来：t489u 的改动在生成路径上生效了（18:13、18:20 两次 MiniMax H3 提示词里已是 Atlas / Sal、带位置衣着），
但 MiniMax H3 不认 Sal / Atlas 这种 Grok 声音名，两人的声音描述仍同是 'a mature male voice'。
本次：同一场声音描述撞了的人加各自的音色；每句台词前加「逐句定位说话人」清单（Strata 不许删）；
对调编号改为建项目 / 打开项目 / 切到这一场时由程序做一次并存进场景，生视频时只检查。不连 Strata / MiniMax。"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import config  # noqa: F401
except ImportError:
    sys.modules["config"] = types.ModuleType("config")

import config_prompt as cp  # noqa: E402

try:
    import project_manager  # noqa: E402,F401
except Exception:  # noqa: BLE001
    sys.modules.setdefault("project_manager", types.ModuleType("project_manager"))


def _pm():
    return sys.modules.setdefault("project_manager", types.ModuleType("project_manager"))


TOM = ("<2> 雨村兄！ <1>(满脸迟疑)  这位仁兄？您是… ……… <2> 我是当年同案被参的张如圭呀！ "
       "<1>(眉眼舒展，轻甩衣袖上前一步)哎呀！原来是如圭兄！不知兄台有何见教？ <2>(一把拉起对方手臂满脸春风)[衣料摩擦声]")
JIA = "man/mature/chinese/賈雨村（穿青色直裰戴儒巾，身姿微側正欲離去）"
ZHANG = "man/mature/chinese/張如圭（穿團花錦緞長袍戴方巾，身姿前傾滿面春風）"


def _split(body):
    m = re.match(r"^(.*?)[（(](.*)[）)]\s*$", body or "")
    return (m.group(1).strip(), m.group(2).strip()) if m else ((body or "").strip(), "")


def _absent(body):
    return _split(body)[0].split("/")[-1] in ("", "不出现", "背景")


def _all_rows(actor):
    return [{"body": b.strip(), "role": "person", "label": f"人物{i}"}
            for i, b in enumerate(str(actor or "").split("|"), 1) if b.strip()]


def _rows(actor):
    return [r for r in _all_rows(actor) if not _absent(r["body"])]


class Base(unittest.TestCase):
    def setUp(self):
        pm = _pm()
        patches = [
            mock.patch.object(pm, "split_actor_motion", _split, create=True),
            mock.patch.object(pm, "_person_body", lambda raw: (raw or "").strip(), create=True),
            mock.patch.object(pm, "_ACTOR_AGE", {}, create=True),
            mock.patch.object(pm, "PROJECT_CONFIG", {}, create=True),
            mock.patch.object(pm, "format_actor_entries", lambda rows: " | ".join(r["body"] for r in rows), create=True),
            mock.patch.object(pm, "actor_entries", lambda text, *a, **k: _all_rows(text), create=True),
            mock.patch.object(pm, "normalize_actor_text",
                              lambda text, *a, **k: " | ".join(r["body"] for r in _all_rows(text)), create=True),
            mock.patch.object(pm, "actor_is_absent", _absent, create=True),
            mock.patch.object(cp, "_scene_speakers", lambda scene: _rows((scene or {}).get("actor") or "")),
            mock.patch.dict(cp._CAST_ORDER, {}, clear=True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def scene(self):
        return {"id": 10803, "actor": f"{JIA} | {ZHANG}", "speak_action": TOM,
                "actor_before_remix": "man/mature/chinese/賈雨村（詫異） | man/mature/chinese/張如圭（欣喜）",
                "speaking_timing": {"text": TOM, "sections": [
                    {"speaker": s, "start": i, "end": i + 1} for i, s in enumerate((2, 1, 2, 1, 2))]},
                "speaker_presence": {"key": "old", "present": [1, 2]}}


class StoredOrderTest(Base):
    def test_normalize_writes_scene_once(self):
        sc = self.scene()
        self.assertEqual(cp.normalize_scene_speaker_order(sc), {2: 1, 1: 2})
        self.assertEqual(sc["actor"], f"{ZHANG} | {JIA}")
        self.assertTrue(sc["speak_action"].startswith("<1> 雨村兄！ <2>(满脸迟疑)"))
        self.assertIn("<1> 我是当年同案被参的张如圭呀！", sc["speak_action"])
        self.assertEqual([s["speaker"] for s in sc["speaking_timing"]["sections"]], [1, 2, 1, 2, 1])
        self.assertEqual(sc["speaking_timing"]["text"], sc["speak_action"])
        self.assertEqual(sc["actor_before_remix"], "man/mature/chinese/張如圭（欣喜） | man/mature/chinese/賈雨村（詫異）")
        self.assertNotIn("speaker_presence", sc)
        self.assertNotIn("speakers_reordered", sc)
        before = json.dumps(sc, ensure_ascii=False, sort_keys=True)
        self.assertEqual(cp.normalize_scene_speaker_order(sc), {})  # 幂等
        self.assertEqual(json.dumps(sc, ensure_ascii=False, sort_keys=True), before)
        # 每一句：编号 → 人物名单里的人，跟对调前一样
        _r, turns, _m = cp.h3_speaker_map(sc)
        self.assertEqual([(t[0], t[1]) for t in turns], [(1, "張如圭"), (2, "賈雨村"), (1, "張如圭"), (2, "賈雨村")])

    def test_missing_opening_mark_gets_one(self):
        sc = dict(self.scene(), speak_action="（空鏡遠景）[靜默暫]\n悲心一點難出仕。<1>你說了許多苦處。<2>(低頭嘆息)")
        self.assertEqual(cp.normalize_scene_speaker_order(sc), {1: 1})
        self.assertTrue(sc["speak_action"].startswith("<1>（空鏡遠景）"))
        self.assertEqual(sc["actor"], f"{JIA} | {ZHANG}")
        before = sc["speak_action"]
        self.assertEqual(cp.normalize_scene_speaker_order(sc), {})
        self.assertEqual(sc["speak_action"], before)

    def test_already_from_one_untouched(self):
        sc = dict(self.scene(), speak_action="<1> 你好 <2> 好")
        self.assertEqual(cp.normalize_scene_speaker_order(sc), {})
        self.assertEqual(sc["actor"], f"{JIA} | {ZHANG}")
        self.assertIn("speaker_presence", sc)

    def test_absent_person_kept(self):
        sc = dict(self.scene(), actor=f"{JIA} | man/mature/chinese/不出现 | {ZHANG}")
        sc.pop("actor_before_remix")
        self.assertEqual(cp.normalize_scene_speaker_order(sc), {2: 1, 1: 2})
        self.assertEqual(sc["actor"], f"{ZHANG} | {JIA} | man/mature/chinese/不出现")

    def test_actor_not_round_trippable_untouched(self):
        sc = self.scene()
        with mock.patch.object(_pm(), "normalize_actor_text", lambda text, *a, **k: "人物1: 旧写法", create=True):
            self.assertEqual(cp.normalize_scene_speaker_order(sc), {})
        self.assertEqual(sc["speak_action"], TOM)

    def test_stale_marker_from_old_copy_ignored(self):
        sc = dict(self.scene(), speakers_reordered={"2": 1})
        self.assertTrue(cp.normalize_scene_speaker_order(sc))
        self.assertNotIn("speakers_reordered", sc)

    def test_video_side_only_warns(self):
        sc = self.scene()
        warn = cp.video_speaker_order_warnings([sc])
        self.assertEqual(len(warn), 1)
        self.assertIn("10803", warn[0])
        self.assertEqual(sc["speak_action"], TOM)  # 没改
        cp.normalize_scene_speaker_order(sc)
        self.assertEqual(cp.video_speaker_order_warnings([sc]), [])


class SaveHookTest(Base):
    def test_normalize_and_save_backs_up_first(self):
        from utility import speaker_order

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "scenes.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("[]")
            saved = []
            wf = types.SimpleNamespace(scenes=[self.scene(), dict(self.scene(), speak_action="<1> 好")], pid="p1",
                                       save_scenes_to_json=lambda: saved.append(1))
            cfg = sys.modules["config"]
            with mock.patch.object(cfg, "get_scenes_path", lambda pid: path, create=True):
                changed = speaker_order.normalize_and_save(wf, log=lambda *_a: None)
                self.assertEqual([i for i, _m in changed], [0])
                self.assertEqual(saved, [1])
                baks = [n for n in os.listdir(tmp) if n.startswith("scenes.json.speaker_order_") and n.endswith(".bak")]
                self.assertEqual(len(baks), 1)
                self.assertEqual(speaker_order.normalize_and_save(wf, log=lambda *_a: None), [])  # 第二次不动
                self.assertEqual(saved, [1])
                self.assertEqual(len([n for n in os.listdir(tmp) if n.endswith(".bak")]), 1)

    def test_backup_missing_file(self):
        from utility import speaker_order

        self.assertEqual(speaker_order.backup_scenes_file(os.path.join(tempfile.gettempdir(), "nope_t490u.json")), "")

    def test_hooks_wired_outside_toms_files(self):
        def src(*p):
            with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
                return f.read()

        disp = src("gui", "workflow", "wf_scene_display.py")
        impl = disp.split("def _update_scene_display_impl", 1)[1]
        self.assertLess(impl.index("normalize_and_save(self.workflow, [scene_data])"),
                        impl.index('scene_data.get("speak_action")'))
        load = src("magic_workflow.py").split("def load_scenes", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("normalize_scenes(self.scenes)", load)
        self.assertIn("backup_scenes_file(scenes_file)", load)
        self.assertIn("normalize_scenes(scenes)", src("gui", "downloader.py"))
        self.assertIn("normalize_scenes(final, log=log)", src("utility", "scene_prep.py"))
        dlg = src("gui", "video_prompt_dialog.py")
        self.assertNotIn("reorder_video_speakers(", dlg)
        self.assertIn("video_speaker_order_warnings(scenes)", dlg)
        for name in ("wf_scene_structure.py", "wf_timeline.py"):
            self.assertNotIn("t490u", src("gui", "workflow", name))


class LineCheckTest(Base):
    def normalized(self):
        sc = self.scene()
        cp.normalize_scene_speaker_order(sc)
        return sc

    def test_timbres_only_when_voice_descriptions_collide(self):
        rows = _rows(f"{ZHANG} | {JIA}")
        self.assertEqual(cp.scene_voice_timbres(rows), {1: "deep, low and steady", 2: "brighter, higher and quicker"})
        mixed = _rows(f"{JIA} | woman/mature/chinese/嬌杏（穿青衣）")
        self.assertEqual(cp.scene_voice_timbres(mixed), {})

    def test_checklist_each_line(self):
        sc = self.normalized()
        rows, turns, _m = cp.h3_speaker_map(sc)
        notes = {1: "seen in Picture 1: wearing a dark red patterned robe and black hat, on the right side",
                 2: "seen in Picture 1: wearing a blue robe and a tall black scholar's cap, standing on the left"}
        out = cp.speaker_line_checklist(rows, turns, notes, {1: 3, 2: 4})
        self.assertEqual(len(out), 5)
        self.assertTrue(all(s.startswith("Line check ") and s.endswith(".") for s in out))
        self.assertTrue(all(". " not in s for s in out))  # 一句一个句号（Strata 后按句换回）
        self.assertIn("Line check 2 of 4: before line 2, find 賈雨村 (S2) in the frame (on the left, 穿青色直裰戴儒巾; "
                      "wearing a blue robe and a tall black scholar's cap), matched by face and clothes to his portrait "
                      "<Picture 4>; only he speaks line 2", out[1])
        self.assertIn("張如圭 (S1) keeps the mouth closed and stays silent", out[1])
        self.assertIn("Line check 3 of 4: before line 3, find 張如圭 (S1)", out[2])
        self.assertIn("on the right, 穿團花錦緞長袍戴方巾", out[2])
        self.assertIn("deep, low and steady", out[2])  # 存好以后按新顺序分声音：張如圭 Sal，賈雨村 Atlas
        self.assertIn("賈雨村 (S2) keeps the mouth closed", out[2])
        self.assertTrue(out[4].startswith("Line check rule: "))
        self.assertIn("never merged into one person's speech", out[4])
        self.assertIn("line 2 賈雨村 (S2) → line 3 張如圭 (S1)", out[4])
        joined = " ".join(out)
        for text in ("雨村兄", "这位仁兄", "我是当年", "哎呀"):
            self.assertNotIn(text, joined)  # 台词不抄第二遍

    def test_no_checklist_for_one_speaker(self):
        sc = dict(self.normalized(), speak_action="<1> 雨村兄！ <1> 好久不见。")
        rows, turns, _m = cp.h3_speaker_map(sc)
        self.assertEqual(cp.speaker_line_checklist(rows, turns), [])

    def test_dialogue_sentences_carry_timbre(self):
        sc = self.normalized()
        rows, turns, _m = cp.h3_speaker_map(sc)
        lines = cp._h3_dialogue_sentences(rows, turns, lang="Chinese", audio_mode="none", notes={}, timeline=[])
        said = [ln for ln in lines if "<d>" in ln]
        self.assertIn("with a mature male voice, deep, low and steady (voice Sal) (S1) says", said[0])
        self.assertIn("with a mature male voice, brighter, higher and quicker (voice Atlas) (S2) says", said[1])
        self.assertIn("own deep, low and steady voice) (S1) answers", said[2])


class StrataKeepsChecksTest(unittest.TestCase):
    ORIG = ("Speaker map: (S1) is A; (S2) is B. Line check 1 of 2: before line 1, find A (S1) in the frame; only he "
            "speaks line 1. Line check 2 of 2: before line 2, find B (S2) in the frame; only he speaks line 2. "
            "Line check rule: never merged: line 1 A (S1) → line 2 B (S2). Exact speech: x. "
            "A (S1) says: <d>[Chinese] 你好</d> B (S2) says: <d>[Chinese] 好</d>")

    def test_restore_dropped_changed_and_extra(self):
        from utility import prompt_polish as pp

        dropped = re.sub(r"Line check [^.]*\. ", "", self.ORIG)
        self.assertNotIn("Line check", dropped)
        fixed = pp.restore_line_checks(self.ORIG, dropped)
        self.assertEqual(pp._sentences_with_prefix(fixed, "Line check "), pp._sentences_with_prefix(self.ORIG, "Line check "))
        self.assertLess(fixed.index("Line check rule"), fixed.index("<d>"))
        changed = self.ORIG.replace("find B (S2)", "find A (S1)")
        self.assertEqual(pp.restore_line_checks(self.ORIG, changed), self.ORIG)
        extra = self.ORIG.replace("Exact speech:", "Line check 3 of 2: made up. Exact speech:")
        self.assertEqual(len(pp._sentences_with_prefix(pp.restore_line_checks(self.ORIG, extra), "Line check ")), 3)
        self.assertEqual(pp.restore_line_checks("no checks", "anything"), "anything")

    def test_strata_told_to_keep(self):
        from utility import prompt_polish as pp

        self.assertIn('copy every sentence starting \\"Line check \\"'.replace("\\", ""), pp._SYS_H3)
        self.assertIn("Line-by-line speaker check (t490u)", pp._SYS_GENERAL)
        src = open(os.path.join(ROOT, "utility", "prompt_polish.py"), encoding="utf-8").read()
        body = src.split("def polish_video_prompt", 1)[1]
        self.assertGreaterEqual(body.count("restore_line_checks(prompt, out)"), 3)


if __name__ == "__main__":
    unittest.main()
