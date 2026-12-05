# -*- coding: utf-8 -*-
"""t489u (MWCA-15): 第 17 场「这位仁兄？您是……」（賈雨村）和「我是当年同案被参的张如圭」（張如圭）在生成的视频里
像同一个人连着说。查下来：讲话解析和程序对调（2 先开口 → 生成副本里换成 <1>，人物名单跟着换）都对，提示词里每句的
(S#) 也对；但两个人同是 man/mature/chinese、都没单独定声音，都拿到这一档第一个声音 Sal，MiniMax 用同一个声音念两人的台词。
测：行尾 <2> + 换行的解析、对调一次且原子（讲话 / 人物 / speaking_timing / speaker_presence）、同一场两人声音不同、
每句台词带认人的位置 / 衣着、Strata 改了说话人就不用它的结果。不连 Strata / MiniMax。"""
from __future__ import annotations

import os
import re
import sys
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
except Exception:  # noqa: BLE001  没装全依赖的机器
    sys.modules.setdefault("project_manager", types.ModuleType("project_manager"))


def _pm():
    """config_prompt 在函数里 import project_manager：别的测试可能换过 sys.modules 里的那个，每次都取当前的。"""
    return sys.modules.setdefault("project_manager", types.ModuleType("project_manager"))

TOM_TEXT = ("<2> 雨村兄！ <1>(满脸迟疑) 这位仁兄？您是……………<2>\n我是当年同案被参的张如圭！\n"
            "<1>(眉眼舒展，轻弯衣袖上前一步)哎呀！原来是如圭兄！不知兄台有何见教？\n<2>(一把拉起对方手臂满脸春风)[衣料摩擦声]")
JIA = "man/mature/chinese/賈雨村（穿青色直裰戴儒巾，身姿微側正欲離去）"
ZHANG = "man/mature/chinese/張如圭（穿團花錦緞長袍戴方巾，身姿前傾滿面春風）"


def _split(body):
    m = re.match(r"^(.*?)[（(](.*)[）)]\s*$", body or "")
    return (m.group(1).strip(), m.group(2).strip()) if m else ((body or "").strip(), "")


def _rows(actor):
    return [{"body": b.strip(), "role": "person", "label": f"人物{i}"} for i, b in enumerate(actor.split("|"), 1) if b.strip()]


class Base(unittest.TestCase):
    def setUp(self):
        pm = _pm()
        patches = [
            mock.patch.object(pm, "split_actor_motion", _split, create=True),
            mock.patch.object(pm, "_person_body", lambda raw: (raw or "").strip(), create=True),
            mock.patch.object(pm, "_ACTOR_AGE", {}, create=True),
            mock.patch.object(pm, "PROJECT_CONFIG", {}, create=True),
            mock.patch.object(pm, "format_actor_entries", lambda rows: " | ".join(r["body"] for r in rows), create=True),
            mock.patch.object(cp, "_scene_speakers", lambda scene: _rows((scene or {}).get("actor") or "")),
            mock.patch.dict(cp._CAST_ORDER, {}, clear=True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def scene(self):
        return {"id": 10803, "actor": f"{JIA} | {ZHANG}", "speak_action": TOM_TEXT,
                "speaking_timing": {"text": TOM_TEXT, "sections": [
                    {"speaker": s, "start": i, "end": i + 1} for i, s in enumerate((2, 1, 2, 1, 2))]},
                "speaker_presence": {"key": "x|1:賈雨村|2:張如圭", "present": [1, 2]}}


class ParseTest(unittest.TestCase):
    def test_tag_at_line_end_then_newline(self):
        from utility.speaking_marks import parse_speaking_turns

        turns = parse_speaking_turns(TOM_TEXT)
        self.assertEqual([t.speaker for t in turns], [2, 1, 2, 1, 2])
        self.assertEqual(turns[2].text, "我是当年同案被参的张如圭！")
        self.assertIn("这位仁兄", turns[1].text)
        crlf = parse_speaking_turns(TOM_TEXT.replace("\n", "\r\n"))
        self.assertEqual([t.speaker for t in crlf], [2, 1, 2, 1, 2])


class ReorderTest(Base):
    def test_swap_once_and_atomic(self):
        sc = self.scene()
        out = cp.reorder_video_speakers(sc)
        self.assertEqual(out["actor"], f"{ZHANG} | {JIA}")
        self.assertTrue(out["speak_action"].startswith("<1> 雨村兄！ <2>(满脸迟疑)"))
        self.assertIn("<1>\n我是当年同案被参的张如圭！", out["speak_action"])
        self.assertEqual([s["speaker"] for s in out["speaking_timing"]["sections"]], [1, 2, 1, 2, 1])
        self.assertEqual(out["speaking_timing"]["text"], out["speak_action"])
        self.assertNotIn("speaker_presence", out)
        self.assertEqual(out["speakers_reordered"], {"2": 1, "1": 2})
        self.assertIs(cp.reorder_video_speakers(out), out)  # 不会再对调一次
        self.assertEqual(sc["speak_action"], TOM_TEXT)  # 存档那一场不变
        self.assertEqual(sc["actor"], f"{JIA} | {ZHANG}")
        self.assertEqual(sc["speaking_timing"]["sections"][0]["speaker"], 2)
        # 每一句：编号 → 人物名单里的人，前后一致
        _rows2, turns, _r = cp.h3_speaker_map(out)
        self.assertEqual([(t[0], t[1]) for t in turns],
                         [(1, "張如圭"), (2, "賈雨村"), (1, "張如圭"), (2, "賈雨村")])  # 第 5 段只有动作、没台词

    def test_stale_timing_dropped(self):
        sc = self.scene()
        sc["speaking_timing"] = dict(sc["speaking_timing"], text="<2> 旧的讲话")
        self.assertNotIn("speaking_timing", cp.reorder_video_speakers(sc))

    def test_first_speaker_already_one_untouched(self):
        sc = dict(self.scene(), speak_action="<1> 你好 <2> 好")
        self.assertIs(cp.reorder_video_speakers(sc), sc)


class VoiceTest(Base):
    def test_two_same_tier_people_get_different_voices(self):
        rows = _rows(f"{JIA} | {ZHANG}")
        self.assertEqual(cp.scene_voice_map(rows), {1: "Sal", 2: "Atlas"})

    def test_voice_follows_person_not_swap(self):
        out = cp.reorder_video_speakers(self.scene())  # 張如圭 先开口 → 生成副本里是 <1>
        v = cp.scene_voice_map(_rows(out["actor"]))
        self.assertEqual(v, {1: "Atlas", 2: "Sal"})  # 賈雨村 还是 Sal，張如圭 还是 Atlas

    def test_saved_choice_wins(self):
        key = cp.actor_voice_storage_key(_split(ZHANG)[0], "person")
        with mock.patch.object(_pm(), "PROJECT_CONFIG", {"actor_voices": {key: "Sal"}}, create=True):
            self.assertEqual(cp.scene_voice_map(_rows(f"{JIA} | {ZHANG}")), {1: "Atlas", 2: "Sal"})

    def test_tier_used_up_repeats(self):
        third = "man/mature/chinese/王掌櫃（穿短褐）"
        v = cp.scene_voice_map(_rows(f"{JIA} | {ZHANG} | {third}"))
        self.assertEqual((v[1], v[2]), ("Sal", "Atlas"))
        self.assertIn(v[3], ("Sal", "Atlas"))

    def test_woman_and_man_unchanged(self):
        v = cp.scene_voice_map(_rows(f"{JIA} | woman/mature/chinese/嬌杏（穿青衣）"))
        self.assertEqual(v, {1: "Sal", 2: "Celeste"})


class CueTest(Base):
    def test_side_from_note_and_clothes_from_actor(self):
        row = _rows(ZHANG)[0]
        self.assertEqual(cp.h3_speaker_cue(row, "seen in Picture 1: Wearing a red brocade robe, He is on the right"),
                         "on the right, 穿團花錦緞長袍戴方巾")
        jia = {"body": "man/mature/chinese/賈雨村（立於左側，穿青色直裰）", "role": "person"}
        self.assertEqual(cp.h3_speaker_cue(jia), "on the left, 穿青色直裰")
        self.assertEqual(cp.h3_speaker_cue({"body": "man/mature/chinese/某人", "role": "person"}), "")

    def test_every_line_names_its_speaker(self):
        out = cp.reorder_video_speakers(self.scene())
        rows, turns, _r = cp.h3_speaker_map(out)
        notes = {1: "He is on the right", 2: "Standing on the left"}
        lines = cp._h3_dialogue_sentences(rows, turns, lang="Chinese", audio_mode="none", notes=notes, timeline=[])
        said = [ln for ln in lines if "<d>" in ln]
        self.assertEqual(len(said), 4)
        self.assertIn("(voice Atlas) (S1) says: <d>[Chinese] 雨村兄！", said[0])
        self.assertIn("(voice Sal) (S2) says: <d>[Chinese] 这位仁兄", said[1])
        self.assertIn("張如圭 (on the right, 穿團花錦緞長袍戴方巾; own brighter, higher and quicker voice) (S1) "
                      "answers in the next separate section: "
                      "<d>[Chinese] 我是当年同案被参的张如圭！", said[2])
        self.assertIn("賈雨村 (on the left, 穿青色直裰戴儒巾; own deep, low and steady voice) (S2) "
                      "answers in the next separate section: "
                      "<d>[Chinese] 哎呀！", said[3])


class StrataGuardTest(unittest.TestCase):
    def test_dialogue_speakers_and_validate(self):
        from utility import prompt_polish as pp

        orig = ("A (S1) says: <d>[Chinese] 雨村兄！</d> x. B (S2) says: <d>[Chinese] 这位仁兄？</d> "
                "A (S1) answers in the next separate section: <d>[Chinese] 我是张如圭！</d>")
        self.assertEqual([s for s, _t in pp.dialogue_speakers(orig)], [1, 2, 1])
        swapped = orig.replace("A (S1) answers", "B (S2) answers")
        self.assertEqual([s for s, _t in pp.dialogue_speakers(swapped)], [1, 2, 2])
        with mock.patch.object(pp, "_dialogue_lines", lambda text, h3: []):
            why = pp.validate(orig, swapped, "minimax_dual")
        self.assertTrue(why)  # 不通过（可能先被别的检查拦下，也可能是说话人那条）
        self.assertIn("never renumber the speakers", pp._SYS_H3)

    def test_validate_reason_is_speaker_change(self):
        from utility import prompt_polish as pp

        src = open(os.path.join(ROOT, "utility", "prompt_polish.py"), encoding="utf-8").read()
        self.assertIn('return "Strata 改了说话人（哪句台词由谁说）"', src)
        self.assertLess(src.index("dialogue_speakers(original)"), src.index("lo, hi = 0.5, 2.0"))

    def test_dialog_no_longer_reorders(self):
        src = open(os.path.join(ROOT, "gui", "video_prompt_dialog.py"), encoding="utf-8").read()
        self.assertEqual(src.count("config_prompt.reorder_video_speakers("), 0)  # t490u: 只在存场景时对调


if __name__ == "__main__":
    unittest.main()
