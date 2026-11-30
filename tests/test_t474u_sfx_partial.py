# -*- coding: utf-8 -*-
"""t474u: 音效窗口 —— 最后那个部分场的秒数可调（档位、默认、边界）、覆盖说明、提示里的秒数、
「生成 (Suno)」每次在 ocreativeteen 里新开 suno.com/create 标签。不连 Strata / Suno / Chrome。"""
import os
import sys
import unittest
from unittest import mock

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
    {"id": 2, "visual": "贡院外人群围观放榜", "speak_action": "贾雨村：中了！"},
    {"id": 3, "visual": "街上鞭炮齐鸣", "speak_action": "(众人道贺)"},
]
DUR = {1: (6.0, "media"), 2: (16.8, "media"), 3: (5.6, "media")}


def _dur(sc):
    return DUR[sc["id"]]


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8-sig") as fh:
        return fh.read()


class ChoicesTest(unittest.TestCase):
    def test_choices_integer_steps_plus_whole(self):
        self.assertEqual(sm.partial_choices(5.6), [1.0, 2.0, 3.0, 4.0, 5.0, 5.6])
        self.assertEqual(sm.partial_choices(5.0), [1.0, 2.0, 3.0, 4.0, 5.0])  # 整秒：不多加一档
        self.assertEqual(sm.partial_choices(3.0), [1.0, 2.0, 3.0])
        self.assertEqual(sm.partial_choices(16.8)[-2:], [16.0, 16.8])
        self.assertEqual(sm.partial_choices(0.6), [0.6])  # 不到 1 秒：只有全场
        self.assertEqual(sm.partial_choices(1.5), [1.0, 1.5])
        self.assertEqual(sm.partial_choices(0), [1.0, 2.0, 3.0, 4.0])  # 长度不知道
        self.assertEqual(sm.partial_choices("x"), [1.0, 2.0, 3.0, 4.0])
        self.assertEqual(min(sm.partial_choices(9.3)), 1.0)  # 最少 1 秒

    def test_default_4_or_whole(self):
        self.assertEqual(sm.default_partial(16.8), 4.0)
        self.assertEqual(sm.default_partial(5.6), 4.0)
        self.assertEqual(sm.default_partial(4.0), 4.0)
        self.assertEqual(sm.default_partial(3.4), 3.4)  # 不足 4 秒 → 全场
        self.assertEqual(sm.default_partial(0.6), 0.6)
        self.assertEqual(sm.default_partial(0), 4.0)

    def test_clamp_and_step_boundaries(self):
        self.assertEqual(sm.clamp_partial(5.6, None), 4.0)
        self.assertEqual(sm.clamp_partial(5.6, 99), 5.6)
        self.assertEqual(sm.clamp_partial(5.6, 0), 1.0)
        self.assertEqual(sm.clamp_partial(5.6, 2.4), 2.0)
        self.assertEqual(sm.clamp_partial(5.6, "bad"), 4.0)
        self.assertEqual(sm.step_partial(5.6, 4, 1), 5.0)
        self.assertEqual(sm.step_partial(5.6, 5, 1), 5.6)
        self.assertEqual(sm.step_partial(5.6, 5.6, 1), 5.6)  # 到头不动
        self.assertEqual(sm.step_partial(5.6, 5.6, -1), 5.0)
        self.assertEqual(sm.step_partial(5.6, 1, -1), 1.0)  # 最少 1 秒
        self.assertEqual(sm.step_partial(0.6, 0.6, -1), 0.6)

    def test_labels(self):
        self.assertEqual(sm.partial_label(5.6, 4.0), "前 4 秒")
        self.assertEqual(sm.partial_label(5.6, 5.6), "全场 5.6 秒")
        self.assertEqual(sm.partial_label(5.0, 5.0), "全场 5.0 秒")
        self.assertEqual(sm.partial_label(0, 4.0), "前 4 秒")


class PlanTest(unittest.TestCase):
    def test_default_and_description(self):
        p = sm.plan_coverage(SCENES, 1, 2, _dur)
        self.assertEqual(p["partial_seconds"], 4.0)
        self.assertEqual(p["total"], 20.8)
        self.assertEqual(sm.describe_coverage(p), "第 2 场全部 16.8 秒 + 第 3 场前 4 秒，共 20.8 秒")
        last = p["segments"][-1]
        self.assertTrue(last["adjustable"])
        self.assertFalse(last["full"])
        self.assertEqual(last["choices"], [1.0, 2.0, 3.0, 4.0, 5.0, 5.6])

    def test_adjusted_and_whole(self):
        p = sm.plan_coverage(SCENES, 1, 2, _dur, partial_seconds=2)
        self.assertEqual((p["total"], p["segments"][-1]["end"]), (18.8, 18.8))
        self.assertIn("第 3 场前 2 秒", sm.describe_coverage(p))
        w = sm.plan_coverage(SCENES, 1, 2, _dur, partial_seconds=5.6)
        self.assertTrue(w["segments"][-1]["full"])
        self.assertEqual(sm.describe_coverage(w), "第 2 场全部 16.8 秒 + 第 3 场全部 5.6 秒，共 22.4 秒")
        big = sm.plan_coverage(SCENES, 1, 2, _dur, partial_seconds=50)
        self.assertEqual(big["partial_seconds"], 5.6)

    def test_three_scenes_and_option_one(self):
        p = sm.plan_coverage(SCENES, 0, 3, _dur, partial_seconds=3)
        self.assertEqual([s["full"] for s in p["segments"]], [True, True, False])
        self.assertEqual([s["adjustable"] for s in p["segments"]], [False, False, True])
        self.assertEqual(p["total"], 25.8)
        one = sm.plan_coverage(SCENES, 0, 1, _dur, partial_seconds=3)
        self.assertIsNone(one["partial_seconds"])  # 选 1：没有可调的场
        self.assertEqual(one["total"], 6.0)
        end = sm.plan_coverage(SCENES, 2, 3, _dur, partial_seconds=2)  # 到最后一场：只剩 1 场
        self.assertIsNone(end["partial_seconds"])
        self.assertEqual(end["total"], 5.6)

    def test_strata_input_and_record_use_new_seconds(self):
        p = sm.plan_coverage(SCENES, 1, 2, _dur, partial_seconds=3)
        txt = sm.build_analysis_input(p, "中国", "明朝")
        self.assertIn("Total length: 19.8 seconds", txt)
        self.assertIn("only the first 3.0 s of this scene", txt)
        rec = sm.make_record(p, {}, "P")
        self.assertEqual((rec["partial_seconds"], rec["duration"], rec["coverage"][-1]["seconds"]), (3.0, 19.8, 3.0))


class PromptSecondsTest(unittest.TestCase):
    def test_prompt_follows_plan_and_refit(self):
        p4 = sm.plan_coverage(SCENES, 1, 2, _dur)
        a = sm.normalize_analysis({"mood": "joyful", "development": [
            {"start": 0, "end": 16.8, "mood": "tense"}, {"start": 16.8, "end": 20.8, "mood": "joyful"}]}, p4)
        txt = sm.build_suno_prompt(a, p4, "中国", "明朝")
        self.assertTrue(txt.startswith("Please generate a 20.8-second"))
        p2 = sm.plan_coverage(SCENES, 1, 2, _dur, partial_seconds=2)
        a2 = sm.refit_analysis(a, p2)
        self.assertEqual(a2["development"][-1]["end"], 18.8)
        txt2 = sm.build_suno_prompt(a2, p2, "中国", "明朝")
        self.assertTrue(txt2.startswith("Please generate a 18.8-second"))
        self.assertIn("end cleanly at 18.8 seconds", txt2)
        self.assertNotIn("20.8", txt2)
        p1 = sm.plan_coverage(SCENES, 1, 2, _dur, partial_seconds=0.5)  # → 1 秒
        a1 = sm.refit_analysis(a, p1)
        self.assertEqual([d["end"] for d in a1["development"]], [16.8, 17.8])
        p0 = sm.plan_coverage(SCENES, 1, 1, _dur)  # 去掉下一场：超出的那段不要
        self.assertEqual(len(sm.refit_analysis(a, p0)["development"]), 1)

    def test_replace_only_seconds_in_edited_prompt(self):
        edited = "Please generate a 20.8-second instrumental clip. MY OWN WORDS. end cleanly at 20.8 seconds. 120.8-second"
        new, n = sm.replace_prompt_seconds(edited, 20.8, 22.4)
        self.assertEqual(n, 2)
        self.assertEqual(new, "Please generate a 22.4-second instrumental clip. MY OWN WORDS. "
                              "end cleanly at 22.4 seconds. 120.8-second")
        same, n0 = sm.replace_prompt_seconds(edited, 20.8, 20.8)
        self.assertEqual((same, n0), (edited, 0))
        self.assertEqual(sm.replace_prompt_seconds("a 20-second clip", 20.0, 21.0), ("a 21-second clip", 1))
        self.assertEqual(sm.replace_prompt_seconds("nothing here", 20.0, 21.0)[1], 0)


class DialogWiringTest(unittest.TestCase):
    def test_partial_controls_and_keys(self):
        d = _src("gui/sfx_music_dialog.py")
        # t482u: 灰色说明「按 −/+ 调整最后一场秒数」去掉了（−/+ 和键盘 −/+ 保留）
        self.assertNotIn("按 −/+ 调整最后一场秒数", d)
        for frag in ("partial_seconds=state[\"partial\"].get(n)", 'text="−"', 'text="+"',
                     "ttk.Combobox(part_row", "<<ComboboxSelected>>", "<minus>", "<KP_Subtract>", "<plus>",
                     "<KP_Add>", "<equal>", "isinstance(w, (tk.Text", "sm.step_partial(", "sm.partial_label(",
                     "sm.refit_analysis(", "sm.sync_prompt_seconds(", "提示是你改过的", 'state["auto_prompt"]',
                     'prev.get("partial_seconds")'):
            self.assertIn(frag, d)
        self.assertNotIn("下一场前 4 秒", d)  # 选项文字不写死秒数
        self.assertNotIn("第三场前 4 秒", d)
        for frag in ('text="打开 Suno"', 'text="拷贝提示词"', "webbrowser", "clipboard_append"):
            self.assertNotIn(frag, d)

    def test_suno_generate_always_fresh_tab(self):
        s = _src("utility/suno_cdp.py")
        self.assertIn("page = _suno_page(browser, status, fresh=not download_only)", s)


class FreshTabTest(unittest.TestCase):
    def test_fresh_opens_new_oct_tab_and_ignores_old(self):
        from utility import chrome_account, suno_cdp

        class Page:
            def __init__(self, url):
                self.url, self.front, self.gone = url, 0, []

            def wait_for_load_state(self, *a, **k):
                pass

            def goto(self, url, **k):
                self.gone.append(url)
                self.url = url

            def bring_to_front(self):
                self.front += 1

        old = Page("https://suno.com/create")
        browser = mock.MagicMock()
        browser.contexts = [mock.MagicMock(pages=[old])]
        fresh = Page("https://suno.com/create")
        seen = []

        def fake_new_page(b, url, status=None):
            seen.append((chrome_account.active(), url))
            return fresh

        with mock.patch.object(chrome_account, "new_page", fake_new_page), \
                mock.patch.object(chrome_account, "learn_contexts", return_value={}):  # t486u: 认不出 ocreativeteen 的旧标签：新开
            got = suno_cdp._suno_page(browser, None, fresh=True)
        self.assertIs(got, fresh)
        self.assertEqual(seen, [(suno_cdp.SUNO_ACCOUNT, suno_cdp.SUNO_CREATE_URL)])
        self.assertEqual(suno_cdp.SUNO_ACCOUNT, chrome_account.OCT)
        self.assertEqual((fresh.front, old.front), (1, 0))
        self.assertNotEqual(chrome_account.active(), chrome_account.OCT)  # 用完切回来

    def test_fresh_none_raises(self):
        from utility import chrome_account, suno_cdp

        with mock.patch.object(chrome_account, "new_page", lambda b, u, s=None: None):
            with self.assertRaises(RuntimeError):
                suno_cdp._suno_page(mock.MagicMock(contexts=[]), None, fresh=True)


if __name__ == "__main__":
    unittest.main()
