# -*- coding: utf-8 -*-
"""t477u (MWCA-11): 音效窗口 —— Suno 提示里的总秒数、end cleanly at N seconds、Mood development 时间段
始终对到当前覆盖总长。复现：存档提示写 17 秒、存档秒数 12（选 2，第 2 场前 12 秒）→ 蓝字 26.4 秒，提示要跟着变成 26.4。
不连 Strata / Suno / Chrome，不开窗口。"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import config  # noqa: F401,E402
except ImportError:  # 没装全依赖的机器
    import types

    sys.modules["config"] = types.ModuleType("config")

from utility import sfx_music as sm  # noqa: E402

SCENES = [
    {"id": 10000, "visual": "金榜題名：贡院外人群围观放榜", "speak_action": "<1> 兄台快看，我真中了！"},
    {"id": 10001, "visual": "街上鞭炮齐鸣", "speak_action": "(众人道贺)"},
]
DUR = {10000: (14.4, "media"), 10001: (16.8, "media")}

OLD_PROMPT = ("Please generate a 17-second instrumental clip: sound-effect-led background music for a film scene. "
              "Instrumental only, no vocals: no singing, no humming, no choir, no lyrics, no spoken words. "
              "Start straight away and end cleanly at 17 seconds. Setting: China, Ming. "
              "Mood: joyful, celebratory. Rhythm: steady, moderate tempo 90–110 BPM, intensity 3/5. "
              "Mood development: 0–6.5 s joyful → 6.5–13 s lively → 13–17 s playful. "
              "Sound effects and ambience lead, the music sits underneath: gongs and drums, crowd cheering. "
              "Mixed like a film soundtrack bed, leaving room for dialogue.")


def _dur(sc):
    return DUR[sc["id"]]


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8-sig") as fh:
        return fh.read()


def _dev_ranges(text):
    m = re.search(r"Mood development:(.*?)\.(?=\s|$)", text)
    return [(float(a), float(b)) for a, b in re.findall(r"(\d+(?:\.\d+)?)–(\d+(?:\.\d+)?) s", m.group(1))]


class SyncPromptTest(unittest.TestCase):
    def _plan(self):
        rec = {"requested": 2, "partial_seconds": 12.0}  # 存档：选 2，第 2 场前 12 秒
        return sm.plan_coverage(SCENES, 0, rec["requested"], _dur, partial_seconds=rec["partial_seconds"])

    def test_repro_saved_17_with_saved_12_becomes_26_4(self):
        plan = self._plan()
        self.assertEqual(plan["total"], 26.4)
        self.assertIn("第 1 场全部 14.4 秒", sm.describe_coverage(plan))
        self.assertEqual(sm.prompt_total_seconds(OLD_PROMPT), 17.0)
        new, n = sm.sync_prompt_seconds(OLD_PROMPT, plan["total"])
        self.assertGreaterEqual(n, 5)
        self.assertTrue(new.startswith("Please generate a 26.4-second instrumental clip"))
        self.assertIn("end cleanly at 26.4 seconds.", new)
        self.assertNotRegex(new, r"(?<![\d.])17(?![\d.])")
        self.assertIn("Mood development: 0–10.1 s joyful → 10.1–20.2 s lively → 20.2–26.4 s playful.", new)
        self.assertIn("intensity 3/5", new)  # 别的数字不动
        self.assertIn("90–110 BPM", new)
        self.assertEqual(sm.prompt_total_seconds(new), 26.4)
        self.assertEqual(sm.sync_prompt_seconds(new, 26.4), (new, 0))  # 已对齐：不再改

    def test_ranges_contiguous_and_end_at_total(self):
        for total in (14.4, 18.4, 26.4, 31.2):
            new, _n = sm.sync_prompt_seconds(OLD_PROMPT, total)
            rs = _dev_ranges(new)
            self.assertEqual(rs[0][0], 0.0)
            self.assertEqual(rs[-1][1], round(total, 1))
            for (a0, b0), (a1, _b1) in zip(rs, rs[1:]):
                self.assertEqual(b0, a1)
            self.assertIn(f"a {sm._fmt(total)}-second", new)
            self.assertIn(f"end cleanly at {sm._fmt(total)} seconds", new)

    def test_user_edited_prompt_scaled_rest_kept(self):
        edited = ("MY OWN WORDS first. Please generate a 17-second clip with erhu. "
                  "Mood development: 0–8.5 s calm (soft erhu) → 8.5–17 s bright. Finish at 17 seconds, 2 gongs.")
        new, n = sm.sync_prompt_seconds(edited, 25.5)
        self.assertEqual(new, "MY OWN WORDS first. Please generate a 25.5-second clip with erhu. "
                              "Mood development: 0–12.8 s calm (soft erhu) → 12.8–25.5 s bright. "
                              "Finish at 25.5 seconds, 2 gongs.")
        self.assertEqual(n, 4)

    def test_mismatched_total_vs_development(self):
        # 总秒数对了、时间段还是旧的（或反过来）：都对齐
        half = OLD_PROMPT.replace("17-second", "26.4-second").replace("at 17 seconds", "at 26.4 seconds")
        new, n = sm.sync_prompt_seconds(half, 26.4)
        self.assertEqual(n, 3)
        self.assertEqual(_dev_ranges(new)[-1][1], 26.4)
        self.assertEqual(sm.sync_prompt_seconds("no seconds here", 26.4), ("no seconds here", 0))
        self.assertIsNone(sm.prompt_total_seconds("no seconds here"))

    def test_sounds_mode_prompt(self):
        p = "Please generate a 17-second sound effect: gongs and drums, over a busy street. No vocals."
        self.assertEqual(sm.sync_prompt_seconds(p, 26.4)[0],
                         "Please generate a 26.4-second sound effect: gongs and drums, over a busy street. No vocals.")

    def test_auto_prompt_built_for_plan_is_already_in_sync(self):
        plan = self._plan()
        a = sm.normalize_analysis({"mood": "joyful", "development": [
            {"start": 0, "end": 6.5, "mood": "joyful"}, {"start": 6.5, "end": 13, "mood": "lively"},
            {"start": 13, "end": 17, "mood": "playful"}]}, plan)
        old_plan = dict(plan, total=17.0)
        old_auto = sm.build_suno_prompt(sm.normalize_analysis(a, old_plan), old_plan, "中国", "明朝")
        self.assertEqual(sm.prompt_total_seconds(old_auto), 17.0)  # 存档里的旧自动提示可以按 17 秒认出来
        fresh = sm.build_suno_prompt(sm.refit_analysis(a, plan), plan, "中国", "明朝")
        self.assertEqual(sm.prompt_total_seconds(fresh), 26.4)
        self.assertEqual(sm.sync_prompt_seconds(fresh, 26.4)[1], 0)


class DialogWiringTest(unittest.TestCase):
    def test_sync_on_open_count_step_save_and_send(self):
        d = _src("gui/sfx_music_dialog.py")
        for frag in ("sm.sync_prompt_seconds(cur, new_total)",
                     "stated = sm.prompt_total_seconds(_prompt())",
                     "fixed = _refit_prompt(stated if stated else total_now)",
                     "_refit_prompt(state[\"plan\"].get(\"total\") or 0.0)  # t477u: 存之前秒数对齐",
                     "# t477u: 发送前再校验一次总秒数 / 时间段"):
            self.assertIn(frag, d)
        self.assertNotIn("if abs(new_total - old_total) < 0.001:\n            return", d.replace("\r\n", "\n"))
        # 发送前校正在读提示之前
        suno = d[d.index("def _suno("):]
        self.assertLess(suno.index("fixed = _refit_prompt("), suno.index("p = _prompt()"))
        # 打开时：先显示存档提示，再校正
        tail = d[d.index('_set_text(prompt_box, prev.get("prompt") or "")'):]  # t481u: 只有分析没有提示也载入
        self.assertIn("_refit_prompt(", tail)
        # 切 1/2/3、调 ± 仍然走 _refit_prompt
        self.assertIn("_replan()\n        _refit_prompt(old_total)", d.replace("\r\n", "\n"))


if __name__ == "__main__":
    unittest.main()
