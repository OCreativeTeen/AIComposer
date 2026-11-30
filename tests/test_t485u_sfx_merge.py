# -*- coding: utf-8 -*-
"""t485u (MWCA-11): 音效窗口合并选项 —— 气氛 + 副气氛 + 氛围 → 气氛；结构 / 旋律 / 律动 / 乐器的两级合并成一个下拉框
（每项一句固定模板）；去掉强度；顺序 类型→内容→气氛→旋律→律动→速度→结构→乐器→语言，3×3 排版、标签两个字 + 全角冒号；
Strata 按这个顺序一步步选、多给 summary；提示在结构那段后空两行写摘要，歌曲的歌词跟在摘要后面；生成歌词带上场景原文、
摘要和全部选项。不连 Strata / Suno，不开真窗口（假 tkinter 借 test_t482u_sfx_layout 的）。"""
import json
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    import config  # noqa: F401,E402
except ImportError:  # 没装全依赖的机器
    sys.modules["config"] = types.ModuleType("config")

from utility import sfx_music as sm  # noqa: E402
from utility import sfx_music_options as so  # noqa: E402
import test_t482u_sfx_layout as L  # noqa: E402  假 tkinter、场景

SCENES = L.SCENES
OLD = {"mood": "joyful", "secondary_mood": "lively", "intensity": 4, "tempo": "fast", "bpm": [108, 124],
       "atmosphere": "Joyful & uplifting rhythm", "content": "Lively Interactions",
       "melody": "Expressive & Lyrical", "melody_style": "Ascending",
       "rhythm": "Groovy & Danceable", "rhythm_style": "Modern Folk",
       "structure": "Build & Evolve", "structure_style": "Layer by layer",
       "instruments": "Traditional", "instruments_style": "Chinese Instruments",
       "expression": "From the market to the banquet.",
       "development": [{"start": 0, "end": 3, "mood": "tense", "intensity": 3, "note": "crowd"}],
       "sfx": ["crowd", "firecrackers"], "ambience": "busy street"}


def _plan(n=2):
    return sm.plan_coverage(SCENES, 0, n, L._dur)


def _a(**kw):
    return sm.normalize_analysis(dict(OLD, **kw), _plan(), "中国")


def _p(a, **kw):
    return sm.build_suno_prompt(a, _plan(), "中国", "明朝", region_en="China", era_en="the Ming dynasty", **kw)


class MergedListsTest(unittest.TestCase):
    def test_sizes_and_sentences(self):
        o = so.options()
        for key in so.MERGED_KEYS:
            items = o[key]
            self.assertTrue(15 <= len(items) <= 30, (key, len(items)))
            self.assertEqual(len(set(items)), len(items), key)
            for label in items:
                self.assertIn(" / ", label)  # 英文 / 中文
                s = so.SENTENCES[key][label]
                self.assertTrue(s.endswith("."), label)
                self.assertNotIn(" / ", s)  # 不带中文那半
                self.assertIn(s, sm.choice_sentence(key, label))
        self.assertIn("Ascending expressive / 上行抒情", o["melody"])
        self.assertEqual(len(o["mood"]), 25)

    def test_merged_longer_than_any_old_dropdown(self):
        o = so.options(reload=True)
        if o["origin"] != "config_prompt":
            self.skipTest("这台机器读不到 config_prompt")
        import config_prompt as cp
        for key, table in (("structure", cp.SUNO_STRUCTURE), ("melody", cp.SUNO_MELODY),
                           ("rhythm", cp.SUNO_RHYTHM_GROOVE), ("instruments", cp.SUNO_INSTRUMENTS)):
            cats = [list(g.keys())[0] for g in table]
            subs = max(len(v) for g in table for v in g.values())
            self.assertGreater(len(o[key]), max(len(cats), subs), key)
        self.assertGreater(len(o["mood"]), len(cp.SUNO_ATMOSPHERE))

    def test_order_and_labels(self):
        self.assertEqual(so.FIELD_KEYS, ("type", "content", "mood", "melody", "rhythm", "tempo", "structure",
                                         "instruments", "vocal_language"))
        self.assertEqual([so.FIELD_LABELS[k] for k in so.FIELD_KEYS],
                         ["类型", "内容", "气氛", "旋律", "律动", "速度", "结构", "乐器", "语言"])
        for k, lab in so.FIELDS:
            self.assertEqual(len(lab), 2, k)
        txt = so.strata_options_text()
        pos = [txt.index(f"Allowed {k}") for k in ("type", "content", "mood", "melody", "rhythm", "tempo",
                                                     "structure", "instruments")]
        self.assertEqual(pos, sorted(pos))
        self.assertNotIn("上行", txt)  # 只给 Strata 英文那半


class MigrationTest(unittest.TestCase):
    def test_old_record(self):
        a = _a()
        self.assertEqual(a["mood"], "Joyful & lively / 欢乐活泼")
        self.assertEqual(a["melody"], "Ascending expressive / 上行抒情")
        self.assertEqual(a["rhythm"], "Modern folk groove / 现代民谣")
        self.assertEqual(a["structure"], "Layer by layer / 层层递进")
        self.assertEqual(a["instruments"], "Chinese traditional / 中国民乐")
        self.assertEqual(a["summary"], "From the market to the banquet.")
        for gone in so.OLD_KEYS:
            self.assertNotIn(gone, a)
        self.assertNotIn("intensity", a["development"][0])
        self.assertEqual(so.mood_base(a), "joyful")
        b = sm.normalize_analysis(dict(a), _plan(), "中国")  # 再存一次：不变
        self.assertEqual(a, b)

    def test_migrate_helpers(self):
        self.assertEqual(so.migrate_mood("horror", "", "Mysterious atmosphere"), "Eerie & horror / 阴森恐怖")
        self.assertEqual(so.migrate_mood("calm"), "Calm & soothing / 舒缓宁静")
        self.assertEqual(so.migrate_choice("structure", "Build & Evolve", "Layer by layer"), "Layer by layer / 层层递进")
        self.assertEqual(so.migrate_choice("melody", "Ascending expressive / 上行抒情"), "Ascending expressive / 上行抒情")

    def test_summary_beats_expression(self):
        self.assertEqual(_a(summary="New words.")["summary"], "New words.")


class PromptTest(unittest.TestCase):
    def test_no_intensity_and_template_sentences(self):
        a = _a(type="instrumental")
        p = _p(a)
        self.assertNotIn("ntensity", p)
        self.assertNotIn("ntensity", json.dumps(a))
        for key in so.MERGED_KEYS:
            self.assertIn(so.SENTENCES[key][a[key]], p)
        self.assertIn("Tempo: fast, 108–124 BPM.", p)
        self.assertIn("Content: Lively Interactions", p)

    def test_summary_after_two_blank_lines(self):
        for kind, head in (("ambient_sfx", "What these sounds underscore: "),
                           ("instrumental", "What the music underscores: "),
                           ("song", "What the song expresses: ")):
            p = _p(_a(type=kind))
            self.assertTrue(p.endswith("\n\n\n" + head + "From the market to the banquet."), kind)
            self.assertEqual(p.count("\n\n\n"), 1)
            self.assertNotIn("\n", p.split("\n\n\n")[0])

    def test_ambient_only_mood(self):
        p = _p(_a(type="ambient_sfx"))
        self.assertIn(so.SENTENCES["mood"]["Joyful & lively / 欢乐活泼"], p)
        for key in ("melody", "rhythm", "structure", "instruments"):
            self.assertNotIn(so.SENTENCES[key][_a()[key]], p)

    def test_song_lyrics_follow_summary(self):
        lyr = "[Verse]\n街市人声喧\n\n[Chorus]\n灯火满长安"
        p = _p(_a(type="song"), lyrics=lyr)
        tail = p.split("\n\n\n", 1)[1]
        self.assertEqual(tail, "What the song expresses: From the market to the banquet.\n\n"
                               "Lyrics (sing these words in Chinese (Mandarin)):\n" + lyr)
        self.assertLessEqual(len(p), sm.SUNO_LIMITS["songs"])

    def test_set_choice(self):
        a = _a(type="instrumental")
        b = sm.normalize_analysis(so.set_choice(a, "rhythm", "Taiko & war drums / 太鼓战鼓"), _plan(), "中国")
        self.assertIn(so.SENTENCES["rhythm"]["Taiko & war drums / 太鼓战鼓"], _p(b))
        c = sm.normalize_analysis(so.set_choice(a, "mood", "Sad & sorrowful / 悲伤哀愁"), _plan(), "中国")
        self.assertEqual(so.mood_base(c), "sad")
        self.assertEqual({d["mood"] for d in c["development"]} - {"tense"}, set())  # 只是换掉旧基本气氛的段


class StrataTest(unittest.TestCase):
    def test_system_order_and_summary(self):
        s = sm.STRATA_SYSTEM
        steps = ["1. type", "2. content", "3. mood", "4. melody", "5. rhythm", "6. tempo", "7. structure",
                 "8. instruments", "9. vocal_language"]
        pos = [s.index(x) for x in steps]
        self.assertEqual(pos, sorted(pos))
        self.assertIn("each step building on every choice made before it", s)
        self.assertIn("use only the allowed values", s)
        keys = list(sm.STRATA_JSON_SCHEMA)
        self.assertEqual(keys[:10], ["type", "content", "mood", "melody", "rhythm", "tempo", "bpm", "structure",
                                     "instruments", "vocal_language"])
        self.assertIn("summary", keys)
        for gone in ("intensity", "secondary_mood", "atmosphere", "expression", "melody_style"):
            self.assertNotIn(gone, keys)

    def test_one_call_new_reply(self):
        calls = []
        reply = {"type": "song", "content": "Ballad", "mood": "Nostalgic & wistful", "melody": "Descending lament",
                 "rhythm": "Free rubato", "tempo": "slow", "bpm": [60, 70], "structure": "Verse & chorus",
                 "instruments": "Guqin & xiao", "vocal_language": "Chinese (Mandarin)",
                 "summary": "A farewell at the ferry.", "development": [], "sfx": [], "ambience": ""}
        a, _w, ok = sm.analyze(_plan(), "中国", "明朝", {}, ask=lambda s, u: calls.append(u) or json.dumps(reply))
        self.assertTrue(ok)
        self.assertEqual(len(calls), 1)
        self.assertEqual(a["melody"], "Descending lament / 下行哀叹")
        self.assertEqual(a["instruments"], "Guqin & xiao / 古琴洞箫")
        self.assertEqual(a["summary"], "A farewell at the ferry.")


class LyricsInputTest(unittest.TestCase):
    def test_input_has_scenes_summary_and_all_choices(self):
        a = _a(type="song")
        u = sm.build_lyrics_input(a, _plan(), "中国", "明朝", {"stage": "红楼梦"})
        for frag in ("Type: ", "Content: Lively Interactions", "Mood: Joyful & lively", "Melody: Ascending expressive",
                     "Rhythm groove: Modern folk groove", "Tempo: fast", "Structure: Layer by layer",
                     "Instruments: Chinese traditional", "Language of the lyrics: Chinese (Mandarin)",
                     "From the market to the banquet.", "月夜江上，贾雨村独坐船头", "前面就是渡口了"):
            self.assertIn(frag, u)


class DialogTest(unittest.TestCase):
    def setUp(self):
        L._Reg.widgets, L._Reg.answers = [], ["1 本场"]
        self.mod = L._load_dialog(L._fake_tk())
        self.asks = []

    def ask(self, system, user):
        self.asks.append(user)
        return json.dumps(dict(OLD, type="instrumental"))

    def test_grid_and_greying(self):
        scenes = [dict(s) for s in SCENES]
        dlg = self.mod.open_sfx_music_dialog(
            None, scenes, 0, duration_of=L._dur, get_place=lambda: ("中国", "明朝"), on_saved=lambda: None,
            ask=self.ask, suno_generate=lambda *a, **k: [], media_dir="", get_stage=lambda: {})
        n = 0
        while dlg.after_q and n < 50:
            dlg.after_q.pop(0)()
            n += 1
        ws = L._Reg.widgets

        def combo(label):
            i = next(i for i, x in enumerate(ws) if x.kw.get("text") == label)
            return next(x for x in ws[i:] if isinstance(x, L._Combobox))
        boxes = {lab: combo(lab + "：") for lab in so.FIELD_LABELS.values()}
        rows = {lab: (c.geo["row"], c.geo["column"]) for lab, c in boxes.items()}
        self.assertEqual(rows, {"类型": (0, 1), "内容": (0, 3), "气氛": (0, 5), "旋律": (1, 1), "律动": (1, 3),
                                "速度": (1, 5), "结构": (2, 1), "乐器": (2, 3), "语言": (2, 5)})
        self.assertEqual(boxes["气氛"].get(), "Joyful & lively / 欢乐活泼")
        self.assertFalse(boxes["语言"].enabled())
        prompt = [x for x in ws if isinstance(x, L._Text)][1].content
        self.assertTrue(prompt.endswith("\n\n\nWhat the music underscores: From the market to the banquet."))

        def pick(c, v):
            c.kw["textvariable"].set(v)
            c.binds["<<ComboboxSelected>>"](None)
        pick(boxes["类型"], "带人声歌曲")
        self.assertTrue(boxes["语言"].enabled())
        pick(boxes["类型"], "环境音效")
        for lab in ("内容", "旋律", "律动", "速度", "结构", "乐器", "语言"):
            self.assertFalse(boxes[lab].enabled(), lab)
        self.assertTrue(boxes["气氛"].enabled())
        self.assertEqual(len(self.asks), 1)


if __name__ == "__main__":
    unittest.main()
