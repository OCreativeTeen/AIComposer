# -*- coding: utf-8 -*-
"""t481u (MWCA-11): 音效窗口并入旧「SUNO音乐提示词生成工具」的选项 —— 类型（可多选）+ 内容 / 氛围 / 结构 / 旋律 /
乐器 / 律动（各带「-」子项）。测：按类型拼提示、下拉框 → JSON、覆盖过期、Strata JSON 缺字段时的兜底。
不连 Strata / Suno，不开窗口。t482u: 类型改成单选（"type"），旧 "types" 迁移；窗口布局的测试在 test_t482u_sfx_layout。
t485u: 两级选项（X / X-）合并成一个下拉框、气氛并进氛围和副气氛、去掉强度：这里的期望跟着改（合并的测试在 test_t485u_sfx_merge）。"""
import json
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
    import types as _types

    sys.modules["config"] = _types.ModuleType("config")

from utility import sfx_music as sm  # noqa: E402
from utility import sfx_music_options as so  # noqa: E402

SCENES = [
    {"id": 11412, "visual": "月夜江上，贾雨村独坐船头，江风吹动衣袖", "speak_action": "(凝望江面)[江水拍岸]"},
    {"id": 10300, "visual": "船行至渡口，岸上马匹嘶鸣，鸟雀惊飞", "speak_action": "<1> 前面就是渡口了。"},
    {"id": 10400, "visual": "渡口酒肆灯火", "speak_action": "<2> 客官里面请！"},
]
DUR = {11412: (3.83, "media"), 10300: (8.4, "media"), 10400: (7.0, "media")}


def _dur(sc):
    return DUR[sc["id"]]


def _plan(n=2, partial=6):
    return sm.plan_coverage(SCENES, 0, n, _dur, partial_seconds=partial)


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8-sig") as fh:
        return fh.read()


BASE = {"mood": "calm", "secondary_mood": "nostalgic", "intensity": 2, "bpm": [50, 65],
        "development": [{"start": 0, "end": 3.8, "mood": "calm"}, {"start": 3.8, "end": 9.8, "mood": "nostalgic"}],
        "sfx": ["wind through pine trees", "water lapping", "horse neighing", "birdsong"],
        "ambience": "quiet moonlit river night"}


def _analysis(**kw):
    d = dict(BASE)
    d.update(kw)
    return sm.normalize_analysis(d, _plan(), "中国")


def _prompt(a, plan=None, mode=sm.SUNO_MODE_SONGS):
    return sm.build_suno_prompt(a, plan or _plan(), "中国", "明朝", region_en="China", era_en="the Ming dynasty",
                                mode=mode)


class AssemblyByTypeTest(unittest.TestCase):
    def test_old_sfx_plus_instrumental_migrates_to_instrumental(self):
        a = _analysis(types=["ambient_sfx", "instrumental"])  # t481u 的旧数据
        self.assertEqual(a["type"], "instrumental")
        p = _prompt(a)
        self.assertTrue(p.startswith("Please generate a 9.8-second instrumental clip: background music for a film scene"))
        self.assertIn("no vocals", p)
        self.assertIn("end cleanly at 9.8 seconds", p)
        self.assertIn("Light scene sounds under the music: wind through pine trees", p)
        self.assertIn("horse neighing", p)  # t482u: 动物声并进环境声
        self.assertIn("Leading instruments: Chinese traditional instruments", p)  # t485u: 乐器按「乐器」下拉框

    def test_choices_line(self):
        a = _analysis(type="instrumental", structure="Build & Evolve", structure_style="Layer by layer",
                      melody="Atmospheric", melody_style="Ambient", rhythm="Serene", rhythm_style="Lo-fi Chill Reggae",
                      instruments="Traditional", instruments_style="Chinese Instruments", content="Love Story",
                      atmosphere="Light & relaxing rhythm")
        p = _prompt(a)
        # t485u: 旧的两级值迁移成合并后的一项，每项一句固定模板
        self.assertEqual((a["structure"], a["melody"], a["rhythm"], a["instruments"]),
                         ("Layer by layer / 层层递进", "Ambient drone / 空灵铺陈", "Serene ambient pulse / 平静脉动",
                          "Chinese traditional / 中国民乐"))
        for frag in ("Content: Love Story (Romance", "Mood: calm and soothing",
                     "Structure: builds layer by layer", "Leading melody: an ambient, drone-based line",
                     "Leading instruments: Chinese traditional instruments", "Rhythm groove: a serene ambient pulse"):
            self.assertIn(frag, p)
        self.assertNotIn("层层", p)  # 提示只用英文模板句
        self.assertTrue(p.startswith("Please generate a 9.8-second instrumental clip: background music for a film scene."))
        self.assertLessEqual(len(p), sm.SUNO_PROMPT_MAX)

    def test_song_sung_in_region_language(self):
        p = _prompt(_analysis(types=["song", "ambient_sfx"]))  # 旧数据：有歌曲 → 歌曲
        self.assertTrue(p.startswith("Please generate a 9.8-second song with sung vocals"))
        self.assertIn("lyrics sung in Chinese (Mandarin)", p)
        self.assertNotIn("no vocals", p)
        self.assertNotIn("Instrumental only", p)
        self.assertIn("keeping the vocals soft and leaving room for dialogue", p)
        self.assertIn("end cleanly at 9.8 seconds", p)
        jp = sm.build_suno_prompt(sm.normalize_analysis(dict(BASE, type="song"), _plan(), "日本"), _plan(), "日本")
        self.assertIn("lyrics sung in Japanese", jp)
        own = _prompt(_analysis(type="song", vocal_language="Cantonese"))
        self.assertIn("lyrics sung in Cantonese", own)

    def test_sfx_only(self):
        a = _analysis(types=["ambient_sfx", "animal_sfx"])
        self.assertEqual(a["type"], "ambient_sfx")
        p = _prompt(a)
        self.assertTrue(p.startswith("Please generate a 9.8-second sound-effect clip for a film scene: realistic "
                                     "environmental sounds only (nature, the animals and vehicles the scene calls for), "
                                     "no music"))
        self.assertIn("Sounds: wind through pine trees, water lapping, horse neighing, birdsong", p)
        for no in ("Leading instruments", "BPM", "Leading melody", "Content:"):
            self.assertNotIn(no, p)
        self.assertIn("Mood: calm and soothing", p)  # t485u: 环境音效只写气氛那句
        self.assertIn("Mixed as a film sound bed, leaving room for dialogue.", p)
        self.assertEqual(_analysis(types=["animal_sfx"])["type"], "ambient_sfx")  # 动物音效并进环境音效

    def test_seconds_sync_works_on_every_type(self):
        for t in ("song", "ambient_sfx", "instrumental"):
            p = _prompt(_analysis(type=t))
            new, n = sm.sync_prompt_seconds(p, 12.4)
            self.assertGreaterEqual(n, 2, t)
            self.assertIn("end cleanly at 12.4 seconds", new)
            self.assertIn("12.4-second", new)

    def test_old_analysis_without_types(self):
        a = sm.normalize_analysis({k: v for k, v in BASE.items()}, _plan())
        self.assertEqual(a["type"], "instrumental")  # 以前的默认「音效 + 纯器乐」→ 纯器乐
        self.assertIn("instrumental clip: background music", _prompt(a))
        self.assertIn("wind through pine trees", _prompt(a))


class ChoiceSyncTest(unittest.TestCase):
    def test_set_choice_updates_json_and_prompt(self):
        a = _analysis(type="instrumental")
        p0 = _prompt(a)
        other = next(c for c in so.options()["structure"] if c != a["structure"])  # t485u: 合并后只有一个下拉框
        a2 = sm.normalize_analysis(so.set_choice(a, "structure", other), _plan())
        self.assertEqual(a2["structure"], other)
        self.assertNotIn("structure_style", a2)
        p1 = _prompt(a2)
        self.assertNotEqual(p0, p1)
        self.assertIn(so.SENTENCES["structure"][other], p1)
        self.assertEqual(_prompt(a2), p1)  # 确定性：同样的 JSON 拼出同样的提示
        json.dumps(a2, ensure_ascii=False)  # 能放进 JSON 框

    def test_set_type(self):
        a = _analysis()
        a2 = sm.normalize_analysis(so.set_choice(a, "type", "song"), _plan())
        self.assertEqual(a2["type"], "song")
        self.assertNotIn("types", a2)
        self.assertIn("song with sung vocals", _prompt(a2))

    def test_values_for(self):
        o = so.options()
        self.assertEqual(so.values_for("content"), o["content"])
        self.assertEqual(so.values_for("rhythm"), o["rhythm"])  # t485u: 律动只有一个下拉框
        self.assertEqual(so.values_for("rhythm_style"), [])
        self.assertEqual(so.CHOICE_KEYS, ("content", "mood", "melody", "rhythm", "structure", "instruments"))
        self.assertEqual([n for _k, n in so.TYPES], ["环境音效", "纯器乐", "带人声歌曲"])  # t482u: 三选一

    def test_options_same_as_old_tool(self):
        o = so.options(reload=True)
        if o["origin"] != "config_prompt":
            self.skipTest("这台机器读不到 config_prompt")
        import config_prompt as cp
        self.assertEqual(o["content"], list(cp.SUNO_CONTENT.keys()))  # 内容不合并，仍是旧工具那份表
        # t485u: 合并后的旋律 / 律动 / 结构覆盖了旧工具里的全部子项（迁移时都对得上）
        for key, table in (("structure", cp.SUNO_STRUCTURE), ("melody", cp.SUNO_MELODY),
                           ("rhythm", cp.SUNO_RHYTHM_GROOVE)):
            for group in table:
                for cat, subs in group.items():
                    for sub in subs:
                        self.assertTrue(so.migrate_choice(key, cat, sub), (key, sub))


class CoverageTest(unittest.TestCase):
    def test_stale_only_when_scenes_change(self):
        p2 = _plan(2, 6)
        cov = sm.coverage_key(p2)
        self.assertEqual(cov, ["11412", "10300"])
        self.assertFalse(sm.analysis_is_stale(cov, _plan(2, 3)))  # 只改最后一场秒数：不算变
        self.assertTrue(sm.analysis_is_stale(cov, _plan(1)))
        self.assertTrue(sm.analysis_is_stale(cov, _plan(3, 4)))
        self.assertTrue(sm.analysis_is_stale([], p2))

    def test_record_keeps_analysis_coverage(self):
        a = _analysis(type="song")
        rec = sm.make_record(_plan(2), a, "P", analysis_coverage=["11412"])
        self.assertEqual(rec["analysis_coverage"], ["11412"])
        self.assertEqual((rec["type"], rec["instrumental"]), ("song", False))
        rec2 = sm.make_record(_plan(2), _analysis(), "P")
        self.assertEqual(rec2["analysis_coverage"], ["11412", "10300"])
        self.assertTrue(rec2["instrumental"])
        self.assertEqual(sm.analysis_coverage_of(rec), ["11412"])
        old = {"analysis": {"mood": "calm"}, "coverage": [{"index": 6, "id": 11412}, {"index": 7, "id": 10300}]}
        self.assertEqual(sm.analysis_coverage_of(old), ["11412", "10300"])  # 旧记录：按它的 coverage
        self.assertEqual(sm.analysis_coverage_of({"prompt": "P"}), [])  # 没分析


class StrataParsingTest(unittest.TestCase):
    def test_full_answer(self):
        reply = dict(BASE, type="instrumental", content="Ballad", mood="Mysterious & curious",
                     structure="Circular reprise", melody="Ambient drone", instruments="Chinese traditional",
                     rhythm="Serene ambient pulse", summary="A lonely night on the river.")
        seen = {}
        a, why, ok = sm.analyze(_plan(), "中国", "明朝", {"stage": "红楼梦"},
                                ask=lambda s, u: seen.update(s=s, u=u) or json.dumps(reply))
        self.assertTrue(ok)
        self.assertEqual(a["structure"], "Circular reprise / 循环再现")  # t485u: 英文那半也认
        self.assertEqual(a["mood"], "Mysterious & curious / 神秘好奇")
        self.assertEqual(a["instruments"], "Chinese traditional / 中国民乐")
        self.assertEqual(a["summary"], "A lonely night on the river.")
        for frag in ("Allowed type (choose exactly one)", "ambient_sfx", "song", "Allowed content", "Allowed mood",
                     "Allowed rhythm", "lyrics are sung in: Chinese (Mandarin)"):
            self.assertIn(frag, seen["u"])
        for frag in ('"type"', '"summary"', '"vocal_language"', "weak atmosphere get ambient_sfx"):
            self.assertIn(frag, seen["s"])
        for gone in ('"structure_style"', '"intensity"', '"secondary_mood"', '"atmosphere"', '"expression"'):
            self.assertNotIn(gone, seen["s"])

    def test_missing_and_bad_fields_fall_back(self):
        reply = {"mood": "horror", "intensity": 4, "types": "环境音效、纯器乐", "rhythm_style": "Taiko Drums",
                 "melody": "No Such Melody", "atmosphere": "mysterious atmosphere", "structure_style": "bogus"}
        a, _why, ok = sm.analyze(_plan(), "中国", "明朝", {}, ask=lambda s, u: json.dumps(reply))
        self.assertTrue(ok)
        self.assertEqual(a["type"], "instrumental")  # 「环境音效、纯器乐」→ 纯器乐
        self.assertEqual(a["mood"], "Eerie & horror / 阴森恐怖")  # t485u: 旧的气氛 + 氛围 → 合并后的气氛
        self.assertEqual(a["rhythm"], "Taiko & war drums / 太鼓战鼓")  # 旧的子项 → 合并后的那一项
        d = so.default_choices("horror", "china")
        self.assertEqual(a["melody"], d["melody"])  # 认不出：按气氛的默认值
        self.assertEqual(a["structure"], d["structure"])
        self.assertEqual(a["instruments"], "Chinese traditional / 中国民乐")  # 没给：按地域
        self.assertNotIn("intensity", a)
        self.assertEqual(a["vocal_language"], "Chinese (Mandarin)")
        for k in so.CHOICE_KEYS:
            self.assertTrue(a[k], k)

    def test_no_type_from_strata_keeps_old_default(self):
        a, _w, ok = sm.analyze(_plan(), "中国", "明朝", {}, ask=lambda s, u: '{"mood": "calm"}')
        self.assertTrue(ok)
        self.assertEqual(a["type"], "instrumental")

    def test_strata_down_guess_types(self):
        quiet = [{"id": 1, "visual": "清晨林间小路", "speak_action": "(缓步前行)[落叶沙沙]"}]
        p = sm.plan_coverage(quiet, 0, 1, lambda sc: (6.0, "media"))
        a, why, ok = sm.analyze(p, "中国", "明朝", {}, ask=lambda s, u: (_ for _ in ()).throw(TimeoutError("down")))
        self.assertFalse(ok)
        self.assertIn("关键字粗估", why)
        self.assertEqual(a["type"], "ambient_sfx")  # 没对白、气氛弱：只要音效
        self.assertFalse(sm.plan_has_dialogue(p))
        horror = [{"id": 2, "visual": "阴森古宅，鬼影闪过", "speak_action": "<1> 谁在那里？"}]
        a2, *_ = sm.analyze(sm.plan_coverage(horror, 0, 1, lambda sc: (6.0, "media")), "中国", "明朝", {},
                            ask=lambda s, u: "not json")
        self.assertEqual(a2["type"], "instrumental")  # 气氛强：纯器乐
        birds = [{"id": 3, "visual": "山林鸟鸣", "speak_action": "(抬头)"}]
        a3 = sm.guess_analysis(sm.plan_coverage(birds, 0, 1, lambda sc: (6.0, "media")), "中国")
        self.assertEqual(a3["type"], "ambient_sfx")  # 鸟叫也是环境音效

    def test_match_helper(self):
        o = so.options()
        self.assertEqual(so.match("layer by layer", o["structure"]), o["structure"][0])
        self.assertEqual(so.match("层层递进", o["structure"]), o["structure"][0])
        self.assertEqual(so.match("nothing like it", o["mood"]), "")
        self.assertEqual(so.normalize_type("song, 动物音效"), "song")
        self.assertEqual(so.normalize_type("???"), so.DEFAULT_TYPE)


class DialogWiringTest(unittest.TestCase):
    def test_dialog(self):
        d = _src("gui/sfx_music_dialog.py").replace("\r\n", "\n")
        for frag in ("so.FIELD_KEYS", 'state="readonly", width=30',
                     'cb.bind("<<ComboboxSelected>>", lambda _e, k=_ck: _on_choice(k))',
                     "so.set_choice(state[\"analysis\"], key, value, opts)", "_set_auto_prompt(_prompt_from(state[\"analysis\"]))",
                     "没有问 Strata", "dlg.after(150, _opening)", "这次覆盖几场？", "已有分析，要重新分析吗？",
                     '["重新分析", "沿用"]', "sm.analysis_is_stale(state[\"analysis_cov\"], state[\"plan\"])",
                     "dlg.after(0, lambda: _done(*res, cov))", "analysis_coverage=state[\"analysis_cov\"]",
                     "_sync_choices()"):
            self.assertIn(frag, d)
        gen = d[d.index("    def _generate():"):d.index("    def _on_json_edit(")]
        self.assertIn("_buttons(False)", gen)
        self.assertIn("threading.Thread(target=work, daemon=True).start()", gen)
        opening = d[d.index("    def _opening():"):]
        self.assertLess(opening.index("这次覆盖几场？"), opening.index("已有分析，要重新分析吗？"))
        self.assertIn("if not _prompt():", opening)  # 沿用时提示不会是空的


if __name__ == "__main__":
    unittest.main()
