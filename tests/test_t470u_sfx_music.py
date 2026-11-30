# -*- coding: utf-8 -*-
"""t470u: 本场内容「音效」—— 覆盖范围、Strata 分析（假的）、配置表、Suno 提示、存档、接线。不连 Strata / Suno。"""
import ast
import json
import os
import sys
import tempfile
import textwrap
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utility import sfx_music as sm  # noqa: E402
from utility import sfx_music_config as cfg  # noqa: E402
from utility import sfx_music_options as so  # noqa: E402

SCENES = [
    {"id": 11, "visual": "明代贡院外，人群围观放榜，贾雨村挤到榜前",
     "speak_action": "贾雨村（激动地指着榜）：中了！我中了！"},
    {"id": 12, "visual": "街上鞭炮齐鸣，众人恭喜", "speak_action": "(众人拱手道贺)"},
    {"id": 13, "visual": "夜里书房", "speak_action": "(贾雨村独坐)"},
]
DUR = {11: (6.6, "media"), 12: (5.2, "media"), 13: (3.0, "media")}


def _dur(scene):
    return DUR[scene["id"]]


STRATA_REPLY = "```json\n" + json.dumps({
    "mood": "joyful", "secondary_mood": "lively", "tempo": "fast", "bpm": [108, 124], "intensity": 4,
    "development": [
        {"start": 0, "end": 3, "mood": "tense", "intensity": 3, "note": "scholars crowd the posted list"},
        {"start": 3, "end": 6.6, "mood": "joyful", "intensity": 4, "note": "Jia Yucun finds his name"},
        {"start": 6.6, "end": 99, "mood": "热闹", "intensity": 9, "note": "firecrackers"},
    ],
    "sfx": ["crowd murmur", "excited cheering", "firecrackers", "gongs", "crowd murmur"],
    "ambience": "busy Ming-dynasty street outside the examination hall",
    "summary": "festive bed under the celebration",
}) + "\n```"


class CoverageTest(unittest.TestCase):
    def test_one_two_three(self):
        p1 = sm.plan_coverage(SCENES, 0, 1, _dur)
        self.assertEqual((p1["count"], p1["total"]), (1, 6.6))
        self.assertTrue(p1["segments"][0]["full"])
        p2 = sm.plan_coverage(SCENES, 0, 2, _dur)
        self.assertEqual(p2["total"], 10.6)
        self.assertEqual([s["full"] for s in p2["segments"]], [True, False])
        self.assertEqual(p2["segments"][1]["seconds"], 4.0)
        self.assertEqual((p2["segments"][1]["start"], p2["segments"][1]["end"]), (6.6, 10.6))
        p3 = sm.plan_coverage(SCENES, 0, 3, _dur)
        # t474u: 第三场只有 3 秒 → 默认就是全场 3 秒，说明写「全部」
        self.assertEqual([s["full"] for s in p3["segments"]], [True, True, True])
        self.assertEqual(p3["total"], 14.8)
        self.assertIn("第 3 场全部 3.0 秒", sm.describe_coverage(p3))

    def test_clamped_at_project_end(self):
        p = sm.plan_coverage(SCENES, 1, 3, _dur)
        self.assertEqual((p["requested"], p["count"], p["clamped"]), (3, 2, True))
        self.assertEqual(p["total"], 8.2)  # 第 2 场全部 + 第 3 场前 3 秒
        self.assertIn("已到最后一场", sm.describe_coverage(p))
        last = sm.plan_coverage(SCENES, 2, 2, _dur)
        self.assertEqual((last["count"], last["total"]), (1, 3.0))
        self.assertTrue(last["segments"][0]["full"])

    def test_max_three_and_bad_count(self):
        many = SCENES + [{"id": 14}, {"id": 15}]
        d = {**DUR, 14: (2.0, "media"), 15: (2.0, "media")}
        p = sm.plan_coverage(many, 0, 9, lambda s: d[s["id"]])
        self.assertEqual(p["count"], 3)
        self.assertEqual(sm.plan_coverage(many, 0, "x", lambda s: d[s["id"]])["count"], 1)

    def test_missing_and_estimate(self):
        p = sm.plan_coverage(SCENES, 0, 2, lambda s: (0.0, "") if s["id"] == 11 else (0.0, ""))
        self.assertEqual(p["missing"], [0])
        self.assertEqual(p["total"], 4.0)  # 下一场长度不知道 → 按 4 秒
        self.assertIn("没有音频 / 视频长度", sm.describe_coverage(p))
        e = sm.plan_coverage(SCENES, 0, 1, lambda s: (5.0, "estimate"))
        self.assertIn("（估算）", sm.describe_coverage(e))

    def test_duration_error_logged_not_raised(self):
        def boom(_s):
            raise RuntimeError("x")
        p = sm.plan_coverage(SCENES, 0, 1, boom)
        self.assertEqual(p["missing"], [0])


class ConfigTableTest(unittest.TestCase):
    def test_region_mapping(self):
        self.assertEqual(cfg.region_key("中国"), "china")
        self.assertEqual(cfg.region_key("日本"), "japan")
        self.assertEqual(cfg.region_key("欧洲"), "western")
        self.assertEqual(cfg.region_key("美国"), "western")
        self.assertEqual(cfg.region_key("中东"), "middle_east")
        self.assertEqual(cfg.region_key("埃及"), "middle_east")
        self.assertEqual(cfg.region_key("火星"), "generic")
        self.assertEqual(cfg.region_key("", "中国"), "china")  # 舞台带出的地域

    def test_tom_china_examples(self):
        def inst(m):
            return " ".join(cfg.music_spec("中国", m, "明朝")["instruments"]).lower()
        self.assertIn("pipa", inst("tense"))
        self.assertIn("sizhu", inst("joyful"))
        self.assertIn("joy", cfg.music_spec("中国", "joyful")["style"])
        self.assertIn("erhu", inst("sad"))
        self.assertIn("guzheng", inst("lively"))
        self.assertIn("yangqin", inst("bright"))

    def test_other_regions(self):
        self.assertIn("shakuhachi", " ".join(cfg.music_spec("日本", "calm")["instruments"]))
        self.assertIn("taiko", " ".join(cfg.music_spec("日本", "joyful")["instruments"]))
        self.assertIn("oud", " ".join(cfg.music_spec("中东", "joyful")["instruments"]))
        self.assertIn("darbuka", " ".join(cfg.music_spec("中东", "joyful")["instruments"]))
        self.assertIn("piano", " ".join(cfg.music_spec("欧洲", "calm")["instruments"]))
        self.assertTrue(cfg.music_spec("火星", "sad")["instruments"])

    def test_every_region_has_every_mood(self):
        for r, rows in cfg.TABLE.items():
            for m in cfg.MOODS:
                cell = rows.get(m)
                self.assertTrue(cell and cell["instruments"] and cell["style"] and cell["rhythm"], (r, m))

    def test_era_tweaks(self):
        self.assertEqual(cfg.era_kind("明朝"), "ancient")
        self.assertEqual(cfg.era_kind("现代"), "modern")
        self.assertEqual(cfg.era_kind("1980年代"), "modern")
        self.assertEqual(cfg.era_kind("19世纪法国"), "ancient")
        self.assertEqual(cfg.era_kind(""), "")
        self.assertIn("no synths", cfg.music_spec("中国", "joyful", "明朝")["era_style"])
        self.assertIn("soft piano", cfg.music_spec("中国", "joyful", "现代")["instruments"])
        self.assertIn("lute", cfg.music_spec("欧洲", "calm", "中世纪")["instruments"])

    def test_mood_words(self):
        self.assertEqual(cfg.mood_key("紧张"), "tense")
        self.assertEqual(cfg.mood_key("Festive"), "joyful")
        self.assertEqual(cfg.mood_key("清新"), "bright")
        self.assertEqual(cfg.mood_key("悲伤"), "sad")
        self.assertEqual(cfg.mood_key("???"), "")

    def test_missing_cell_uses_generic_plus_palette(self):
        saved = cfg.TABLE["japan"].pop("playful")
        try:
            spec = cfg.music_spec("日本", "playful")
            self.assertEqual(spec["instruments"][:3], cfg.PALETTES["japan"])
            self.assertEqual(spec["style"], cfg.TABLE["generic"]["playful"]["style"])
        finally:
            cfg.TABLE["japan"]["playful"] = saved

    def test_json_overrides(self):
        import copy
        saved = (copy.deepcopy(cfg.TABLE), copy.deepcopy(cfg.MOODS), dict(cfg.REGION_ALIASES))
        try:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "t.json")
                with open(p, "w", encoding="utf-8") as fh:
                    json.dump({"moods": {"festive2": {"zh": "喜庆", "en": "festive", "bpm": [100, 130], "intensity": 4}},
                               "regions": {"china": {"festive2": {"instruments": ["suona"], "style": "s", "rhythm": "r"}}},
                               "region_aliases": {"朝鲜": "china"}}, fh, ensure_ascii=False)
                self.assertTrue(cfg.load_overrides(p))
            self.assertEqual(cfg.music_spec("朝鲜", "festive2")["instruments"], ["suona"])
            self.assertFalse(cfg.load_overrides(os.path.join(ROOT, "no_such.json")))
        finally:
            cfg.TABLE.clear(); cfg.TABLE.update(saved[0])
            cfg.MOODS.clear(); cfg.MOODS.update(saved[1])
            cfg.REGION_ALIASES.clear(); cfg.REGION_ALIASES.update(saved[2])


class AnalysisTest(unittest.TestCase):
    def setUp(self):
        self.plan = sm.plan_coverage(SCENES, 0, 2, _dur)

    def test_input_has_setting_and_scenes_in_order(self):
        seen = {}

        def ask(system, user):
            seen.update(system=system, user=user)
            return STRATA_REPLY

        a, why, ok = sm.analyze(self.plan, "中国", "明朝", {"stage": "儒林外史", "brief": "科举"},
                                region_en="China", era_en="the Ming dynasty", ask=ask)
        self.assertTrue(ok)
        u = seen["user"]
        for frag in ("中国 (China)", "明朝 (the Ming dynasty)", "Story stage: 儒林外史", "Total length: 10.6",
                     "[1] 0.0–6.6 s (whole scene)", "[2] 6.6–10.6 s (only the first 4.0 s",
                     "贾雨村（激动地指着榜）", "(众人拱手道贺)", "Development mood keys: joyful"):  # t485u
            self.assertIn(frag, u)
        self.assertLess(u.index("贾雨村"), u.index("众人拱手"))
        self.assertIn("JSON object only", seen["system"])
        self.assertIn("no vocals", seen["system"])

    def test_normalized(self):
        a, _w, _ok = sm.analyze(self.plan, ask=lambda s, u: STRATA_REPLY)
        # t485u: 气氛 + 副气氛合并成一个气氛；没有强度
        self.assertEqual((a["mood"], a["tempo"], a["bpm"]), ("Joyful & lively / 欢乐活泼", "fast", [108, 124]))
        self.assertNotIn("intensity", a)
        self.assertNotIn("secondary_mood", a)
        self.assertEqual(a["development"][-1], {"start": 6.6, "end": 10.6, "mood": "lively", "note": "firecrackers"})
        self.assertEqual(a["sfx"].count("crowd murmur"), 1)

    def test_failure_falls_back_to_guess(self):
        def boom(s, u):
            raise TimeoutError("down")
        a, why, ok = sm.analyze(self.plan, ask=boom)
        self.assertFalse(ok)
        self.assertIn("关键字粗估", why)
        self.assertEqual(so.mood_base(a), "joyful")  # t485u: 合并后的气氛 → 基本气氛
        self.assertIn("firecrackers", a["sfx"])
        self.assertNotIn("rain", a["sfx"])  # 贾雨村的「雨」不算下雨
        a2, why2, ok2 = sm.analyze(self.plan, ask=lambda s, u: "sorry, no idea")
        self.assertFalse(ok2)
        self.assertIn("不是 JSON", why2)

    def test_normalize_junk(self):
        a = sm.normalize_analysis({"mood": "??", "bpm": "90-70", "intensity": "x"}, self.plan)
        self.assertEqual(so.mood_base(a), cfg.DEFAULT_MOOD)
        self.assertEqual(a["bpm"], [70, 90])
        self.assertEqual(len(a["development"]), 2)
        self.assertEqual(sm.parse_json_reply("x {\"mood\": \"sad\"} y"), {"mood": "sad"})
        self.assertIsNone(sm.parse_json_reply("nothing"))

    def test_ask_strata_uses_polish_client(self):
        src = open(os.path.join(ROOT, "utility", "sfx_music.py"), encoding="utf-8").read()
        node = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "ask_strata")
        body = ast.get_source_segment(src, node)
        for frag in ("llm_api.STRATA", "_strata_request", "_strata_client"):
            self.assertIn(frag, body)


class SunoPromptTest(unittest.TestCase):
    def test_chinese_ancient_joyful(self):
        plan = sm.plan_coverage(SCENES, 0, 2, _dur)
        a, _w, _ok = sm.analyze(plan, ask=lambda s, u: STRATA_REPLY)
        p = sm.build_suno_prompt(a, plan, "中国", "明朝", region_en="China", era_en="the Ming dynasty")
        self.assertTrue(p.startswith("Please generate a 10.6-second instrumental clip"))  # t471u
        for frag in ("Instrumental only, no vocals", "no singing", "end cleanly at 10.6 seconds", "Setting: China, the Ming dynasty", "Jiangnan sizhu",
                     "no synths", "Tempo: fast, 108–124 BPM", "Mood development: 0–3 s tense",
                     "firecrackers", "busy Ming-dynasty street", "Mood: joyful and lively"):
            self.assertIn(frag, p)
        self.assertNotIn("ntensity", p)  # t485u: 去掉强度
        self.assertLessEqual(len(p), sm.SUNO_PROMPT_MAX)

    def test_limit_drops_details(self):
        plan = sm.plan_coverage(SCENES, 0, 3, _dur)
        a, _w, _ok = sm.analyze(plan, ask=lambda s, u: STRATA_REPLY)
        short = sm.build_suno_prompt(a, plan, "中国", "明朝", limit=700)
        self.assertLessEqual(len(short), 700)
        self.assertIn("Instrumental only", short)
        self.assertTrue(short.startswith("Please generate a 14.8-second"))

    def test_japan_modern_and_generic(self):
        plan = sm.plan_coverage(SCENES, 0, 1, _dur)
        a = sm.normalize_analysis({"mood": "sad"}, plan)
        p = sm.build_suno_prompt(a, plan, "日本", "现代")
        self.assertIn("shakuhachi", p)
        self.assertIn("Mood: sad and sorrowful", p)  # t485u: 配乐表的乐器不再单写一句，乐器按「乐器」下拉框
        g = sm.build_suno_prompt(a, plan, "", "")
        self.assertIn("Leading instruments: solo piano", g)  # t485u: 地域没定 → 乐器默认钢琴独奏
        self.assertNotIn("Setting:", g)


class RecordTest(unittest.TestCase):
    def test_save_and_attach(self):
        plan = sm.plan_coverage(SCENES, 0, 2, _dur)
        a = sm.normalize_analysis({"mood": "joyful"}, plan)
        scene = dict(SCENES[0])
        rec = sm.make_record(plan, a, " PROMPT ", region="中国", era="明朝", stage="儒林外史")
        sm.save_record(scene, rec)
        m = scene[sm.SFX_META_KEY]
        self.assertEqual((m["prompt"], m["duration"], m["count"], m["instrumental"]), ("PROMPT", 10.6, 2, True))
        self.assertEqual([c["id"] for c in m["coverage"]], [11, 12])
        self.assertEqual(m["coverage"][1]["seconds"], 4.0)
        calls = []

        def refresh(sc, key, ext, src, keep):
            calls.append((key, ext, src, keep))
            sc[key] = "/media/" + key + ext
            return None, sc[key]

        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "suno.mp3")
            open(src, "wb").write(b"x")
            new = sm.attach_audio(scene, src, rec, refresh, 10.4)
        self.assertEqual(calls, [("sfx_music_audio", ".mp3", src, True)])
        self.assertEqual(new, "/media/sfx_music_audio.mp3")
        self.assertEqual(scene[sm.SFX_META_KEY]["audio"], new)
        self.assertEqual(scene[sm.SFX_META_KEY]["audio_seconds"], 10.4)
        with self.assertRaises(FileNotFoundError):
            sm.attach_audio(scene, "/no/such.mp3", rec, refresh)


def _method(rel, name, ns):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        src = fh.read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
            return ns[name]
    raise AssertionError(name)


class WiringTest(unittest.TestCase):
    def test_button_right_after_transcribe(self):
        src = open(os.path.join(ROOT, "gui", "workflow", "wf_layout.py"), encoding="utf-8-sig").read()
        a = src.index("self.btn_clip_transcribe.pack(")
        b = src.index('text="音效"')
        c = src.index("self._speech_est_label = ttk.Label(scene_prompt_row")
        self.assertTrue(a < b < c)
        ext = src.find('ttk.Label(scene_prompt_row, text="延长")')  # AI-ACER：延长 / 批处理在本场内容这一排
        if ext >= 0:
            self.assertTrue(a < b < ext)
        self.assertIn("command=self.open_sfx_music_dialog", src[b:c])

    def test_mixin_and_dialog(self):
        src = open(os.path.join(ROOT, "gui", "workflow", "wf_clip_audio.py"), encoding="utf-8").read()
        self.assertIn("def open_sfx_music_dialog(self)", src)
        self.assertIn("refresh_media=refresh_scene_media", src)
        self.assertIn("get_stage=story_stage.project_info", src)
        d = open(os.path.join(ROOT, "gui", "sfx_music_dialog.py"), encoding="utf-8").read()
        for frag in ("sm.plan_coverage", "sm.analyze", "sm.build_suno_prompt", "sm.attach_audio",
                     "threading.Thread", "dlg.after(0"):
            self.assertIn(frag, d)
        # t474u: 「打开 Suno」「拷贝提示词」去掉了
        for frag in ('text="打开 Suno"', 'text="拷贝提示词"', "webbrowser", "def _open_suno", "def _copy"):
            self.assertNotIn(frag, d)

    def test_scene_duration_media_then_estimate(self):
        fake_cp = types.SimpleNamespace(scene_clip_seconds=lambda t: 3.0 if t else 0.0,
                                        h3_speaker_timeline=lambda s: [],
                                        auto_length_for_backend=lambda t, m, n: (None, None, 5.5, None))
        fn = _method("gui/workflow/wf_clip_audio.py", "_sfx_scene_duration", {})
        old = sys.modules.get("config_prompt")
        sys.modules["config_prompt"] = fake_cp
        try:
            media = types.SimpleNamespace(_clip_duration=lambda s: 7.25)
            self.assertEqual(fn(media, {"speak_action": "x"}), (7.25, "media"))
            none = types.SimpleNamespace(_clip_duration=lambda s: 0.0)
            self.assertEqual(fn(none, {"speak_action": "x"}), (5.5, "estimate"))
            self.assertEqual(fn(none, {"speak_action": ""}), (0.0, ""))
        finally:
            if old is not None:
                sys.modules["config_prompt"] = old
            else:
                sys.modules.pop("config_prompt", None)


if __name__ == "__main__":
    unittest.main()
