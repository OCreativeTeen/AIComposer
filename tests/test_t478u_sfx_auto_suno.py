# -*- coding: utf-8 -*-
"""t478u / t479u (MWCA-11): 音效窗口「生成 (Suno)」提示空时自动一条龙
（Strata 分析 → 拼提示 → 秒数校正 → Suno 生成），以及选 2 / 3 时每一场的内容都进 Strata 输入。
全部用 stub：不连 Strata / Suno / Chrome，不开窗口。"""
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
    {"id": 1, "visual": "江边", "speak_action": "(风)"},
    {"id": 2, "visual": "书房", "speak_action": "(翻书)"},
    {"id": 3, "visual": "贡院外人群围观放榜，锣鼓喧天", "speak_action": "<1>(抬頭望向皇榜)[遠處鑼鼓聲] 中了！"},
    {"id": 4, "visual": "街上鞭炮齐鸣，众人道贺", "speak_action": "<2>(微笑拱手) 恭喜雨村兄金榜題名！"},
    {"id": 5, "visual": "夜里酒楼灯火", "speak_action": "<1>(举杯) 干！"},
]
DUR = {1: (6.0, "media"), 2: (4.0, "media"), 3: (5.2, "media"), 4: (8.4, "media"), 5: (7.0, "media")}
STAGE = {"stage": "高潮", "brief": "雨村中举", "region": "中国", "era": "明朝"}
OLD = ("Please generate a 17-second instrumental clip. Start straight away and end cleanly at 17 seconds. "
       "Mood development: 0–8 s joyful → 8–17 s lively. Mixed like a film soundtrack bed.")


def _dur(sc):
    return DUR[sc["id"]]


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8-sig") as fh:
        return fh.read()


def _plan(n=2, partial=5):
    return sm.plan_coverage(SCENES, 2, n, _dur, partial_seconds=partial)  # 「第 3 场起」


class Recorder:
    def __init__(self, analysis_ok=True, build_text=OLD, paths=("a.mp3", "b.mp3")):
        self.log, self.ok, self.build_text, self.paths = [], analysis_ok, build_text, list(paths)

    def status(self, msg):
        self.log.append(("status", msg))

    def analyze(self, plan):
        self.log.append(("analyze", plan["total"]))
        return {"mood": "joyful", "development": []}, ("Strata 分析完成" if self.ok else "Strata 分析失败，改用关键字粗估"), self.ok

    def build(self, analysis):
        self.log.append(("build", analysis.get("mood")))
        return self.build_text

    def on_prompt(self, info):
        self.log.append(("on_prompt", info["step"], info["prompt"]))

    def generate(self, prompt, mode, status):
        self.log.append(("generate", prompt, mode))
        status("Suno 生成中")
        return self.paths

    def kinds(self):
        return [e[0] for e in self.log]

    def run(self, plan, prompt="", analysis=None, mode=sm.SUNO_MODE_SONGS):
        return sm.run_suno_pipeline(plan, prompt, analysis, mode=mode, analyze=self.analyze, build=self.build,
                                    generate=self.generate, status=self.status, on_prompt=self.on_prompt)


class PipelineTest(unittest.TestCase):
    def test_plan_from_scene3_choose2(self):
        p = _plan()
        self.assertEqual(p["total"], 10.2)
        self.assertIn("第 3 场全部 5.2 秒", sm.describe_coverage(p))

    def test_empty_prompt_runs_strata_build_then_suno_in_order(self):
        r = Recorder()
        info = r.run(_plan())
        self.assertEqual(r.kinds(), ["status", "analyze", "build", "on_prompt", "status", "generate", "status"])
        self.assertEqual(r.log[0][1], "正在用 Strata 分析…")
        self.assertTrue(r.log[4][1].startswith("已出提示 → 正在调用 Suno…"))
        self.assertEqual(r.log[1][1], 10.2)
        sent = r.log[5][1]
        self.assertEqual(sent, r.log[3][2])  # 填进框的就是发给 Suno 的
        self.assertTrue(sent.startswith("Please generate a 10.2-second"))  # 秒数校正过
        self.assertIn("end cleanly at 10.2 seconds", sent)
        self.assertIn("8–10.2 s lively", sent.replace("4.8–10.2", "8–10.2"))
        self.assertEqual((info["step"], info["source"], info["paths"]), ("strata", "strata", ["a.mp3", "b.mp3"]))

    def test_strata_failure_uses_guess_and_says_so(self):
        r = Recorder(analysis_ok=False)
        info = r.run(_plan())
        self.assertEqual(info["step"], "guess")
        self.assertTrue(r.log[4][1].startswith("Strata 分析失败，改用关键字粗估 → 已出提示 → 正在调用 Suno…"))
        self.assertIn("generate", r.kinds())

    def test_json_without_prompt_rebuilds_without_strata(self):
        r = Recorder()
        info = r.run(_plan(), "  \n ", {"mood": "lively", "development": []})
        self.assertNotIn("analyze", r.kinds())
        self.assertEqual(r.kinds()[:3], ["build", "on_prompt", "status"])
        self.assertEqual(r.log[0][1], "Lively & bustling / 热闹喧腾")  # t485u: 旧的基本气氛迁移成合并后的气氛
        self.assertEqual(info["step"], "rebuild")

    def test_manual_prompt_goes_straight_to_suno(self):
        r = Recorder()
        info = r.run(_plan(), OLD, {"mood": "sad"})
        self.assertEqual(r.kinds(), ["on_prompt", "status", "generate", "status"])
        self.assertTrue(r.log[0][2].startswith("Please generate a 10.2-second"))
        self.assertTrue(r.log[1][1].startswith("正在调用 Suno…"))
        self.assertEqual(info["step"], "manual")

    def test_too_long_or_empty_does_not_call_suno(self):
        r = Recorder(build_text="x" * 600)
        with self.assertRaises(ValueError):
            r.run(_plan(), mode=sm.SUNO_MODE_SOUNDS)
        self.assertNotIn("generate", r.kinds())
        r2 = Recorder(build_text="   ")
        with self.assertRaises(ValueError):
            r2.run(_plan())
        self.assertNotIn("generate", r2.kinds())

    def test_real_analyze_with_failing_strata_and_real_builder(self):
        plan = _plan()
        seen = {}

        def ask(system, user):
            seen["user"] = user
            raise TimeoutError("strata down")

        r = Recorder()
        info = sm.run_suno_pipeline(
            plan, "", None, mode=sm.SUNO_MODE_SONGS,
            analyze=lambda pl: sm.analyze(pl, "中国", "明朝", STAGE, ask=ask),
            build=lambda a: sm.build_suno_prompt(a, plan, "中国", "明朝"),
            generate=r.generate, status=r.status, on_prompt=r.on_prompt)
        self.assertEqual(info["step"], "guess")
        self.assertIn("锣鼓喧天", seen["user"])
        self.assertTrue(info["prompt"].startswith("Please generate a 10.2-second"))
        self.assertIn("gongs and drums", info["prompt"])  # 关键字粗估也认出了锣鼓
        says = [m for k, m, *_ in r.log if k == "status"]
        self.assertEqual(says[0], "正在用 Strata 分析…")
        self.assertIn("Strata 分析失败", says[1])
        self.assertIn("已出提示 → 正在调用 Suno…", says[1])


class StrataInputTest(unittest.TestCase):  # t479u
    def test_two_scenes_all_content(self):
        txt = sm.build_analysis_input(_plan(2), "中国", "明朝", STAGE)
        for frag in ("Setting region: 中国", "Era: 明朝", "Story stage: 高潮 — 雨村中举", "Stage setting: 中国 / 明朝",
                     "Total length: 10.2 seconds", "(2 scenes, all of them are covered",
                     "[1] 0.0–5.2 s (whole scene) — scene 3 of the story, 5.2 s long",
                     "Visual: 贡院外人群围观放榜，锣鼓喧天", "Speak/action: <1>(抬頭望向皇榜)[遠處鑼鼓聲] 中了！",
                     "[2] 5.2–10.2 s (only the first 5.0 s of this scene) — scene 4 of the story, 8.4 s long; "
                     "the visual and speak/action below are the whole scene, the music covers only its first 5.0 s",
                     "Visual: 街上鞭炮齐鸣，众人道贺", "Speak/action: <2>(微笑拱手) 恭喜雨村兄金榜題名！"):
            self.assertIn(frag, txt)
        self.assertNotIn("酒楼", txt)  # 第 5 场没选
        self.assertNotIn("江边", txt)

    def test_three_scenes_all_content_last_marked(self):
        txt = sm.build_analysis_input(_plan(3, 3), "中国", "明朝", STAGE)
        for frag in ("(3 scenes", "贡院外人群围观放榜", "中了！", "街上鞭炮齐鸣", "恭喜雨村兄",
                     "[2] 5.2–13.6 s (whole scene) — scene 4 of the story", "夜里酒楼灯火", "<1>(举杯) 干！",
                     "[3] 13.6–16.6 s (only the first 3.0 s of this scene) — scene 5 of the story, 7.0 s long"):
            self.assertIn(frag, txt)
        whole = sm.build_analysis_input(_plan(3, 7), "中国", "明朝", STAGE)
        self.assertIn("[3] 13.6–20.6 s (whole scene) — scene 5 of the story, 7.0 s long", whole)

    def test_long_text_not_cut_at_600(self):
        scenes = [dict(SCENES[2], speak_action="说" * 1500 + "尾"), SCENES[3]]
        p = sm.plan_coverage(scenes, 0, 2, _dur, partial_seconds=5)
        self.assertIn("尾", sm.build_analysis_input(p))

    def test_strata_receives_every_scene(self):
        seen = {}
        sm.analyze(_plan(2), "中国", "明朝", STAGE, ask=lambda s, u: seen.setdefault("u", u) and '{"mood": "joyful"}')
        self.assertEqual(len(re.findall(r"^Visual: ", seen["u"], re.M)), 2)
        self.assertEqual(len(re.findall(r"^Speak/action: ", seen["u"], re.M)), 2)


class DialogWiringTest(unittest.TestCase):
    def test_suno_button_autoruns_when_prompt_empty(self):
        d = _src("gui/sfx_music_dialog.py").replace("\r\n", "\n")
        suno = d[d.index("    def _suno(download_only=False):"):]
        self.assertLess(suno.index("if not download_only and not _prompt():"), suno.index("_refit_prompt("))
        self.assertIn("_suno_auto()", suno)
        auto = d[d.index("    def _suno_auto():"):d.index("    def _suno(download_only=False):")]
        for frag in ("_replan()", "sm.parse_json_reply(raw)", "_lock(True)", "sm.run_suno_pipeline(",
                     "sm.analyze(pl, region, era, stage", "sm.build_suno_prompt(a, plan", "generate=suno_generate",
                     "on_prompt=_on_prompt", "threading.Thread(target=work, daemon=True).start()",
                     "_suno_done(paths, err)", "正在用 Strata 分析…"):
            self.assertIn(frag, auto)
        self.assertIn('if state["suno_busy"] or state["busy"]:', d)
        self.assertIn('if state["busy"] or state["suno_busy"]:', d)
        lock = d[d.index("    def _lock(on):"):d.index("    def _suno_done(")]
        self.assertIn("_buttons(not on)", lock)  # t482u: 生成 / 下载 / 生成歌词 一起锁
        self.assertIn("for b in (suno_btn, fetch_btn):", d)
        filled = d[d.index("    def _auto_filled(info):"):d.index("    def _suno_auto():")]
        for frag in ("_set_ana(info[\"analysis\"]", "_set_auto_prompt(info[\"prompt\"])", "_save(quiet=True)"):
            self.assertIn(frag, filled)
        for frag in ('text="生成 (Suno)"', 'text="下载最新 2 个"'):
            self.assertIn(frag, d)
        for frag in ('text="Strata 分析并出提示"', 'text="按分析重拼"'):  # t482u: 这两个按钮去掉了
            self.assertNotIn(frag, d)


if __name__ == "__main__":
    unittest.main()
