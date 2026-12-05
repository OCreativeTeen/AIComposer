# -*- coding: utf-8 -*-
"""t482u (MWCA-11): 音效窗口第二轮 —— 覆盖下拉框（含「全集」）、秒数控件挪到第 1 行右边、去掉 Suno 方式和两个 Strata
按钮、类型三选一下拉框、多了气氛 / 副气氛 / 速度 / 强度 / 歌词语言下拉框、提示里空一行写要烘托 / 表达的内容、
「生成歌词」。窗口用一个假的 tkinter 跑（不开真窗口、不连 Strata / Suno）。
t483u: 蓝色覆盖说明在第 1 行、地域 / 时代 / 舞台 / 配乐表进标题、类型是选项区第一个、歌词框一直显示。"""
import importlib.util
import json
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
    import config  # noqa: F401,E402
except ImportError:  # 没装全依赖的机器
    sys.modules["config"] = types.ModuleType("config")

from utility import sfx_music as sm  # noqa: E402
from utility import sfx_music_options as so  # noqa: E402

SCENES = [
    {"id": 101, "visual": "月夜江上，贾雨村独坐船头，江风吹动衣袖", "speak_action": "(凝望江面)[江水拍岸]"},
    {"id": 102, "visual": "船行至渡口，岸上马匹嘶鸣，马车驶过，鸟雀惊飞", "speak_action": "<1> 前面就是渡口了。"},
    {"id": 103, "visual": "渡口酒肆灯火", "speak_action": "<2> 客官里面请！"},
    {"id": 104, "visual": "酒肆里众人饮酒" * 60, "speak_action": "<1> 干！"},
]
DUR = {101: 3.8, 102: 8.4, 103: 7.0, 104: 5.0}


def _dur(sc):
    return DUR[sc["id"]], "media"


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8-sig") as fh:
        return fh.read().replace("\r\n", "\n")


BASE = {"mood": "calm", "secondary_mood": "nostalgic", "intensity": 2, "tempo": "slow", "bpm": [50, 65],
        "sfx": ["wind", "water lapping", "horse neighing", "cart wheels"], "ambience": "quiet river night",
        "content": "Ballad", "atmosphere": "Light & relaxing rhythm"}


def _a(plan, **kw):
    return sm.normalize_analysis(dict(BASE, **kw), plan, "中国")


def _p(a, plan, **kw):
    return sm.build_suno_prompt(a, plan, "中国", "明朝", region_en="China", era_en="the Ming dynasty", **kw)


class TypeTest(unittest.TestCase):
    def test_three_exclusive_types_and_migration(self):
        self.assertEqual([k for k, _n in so.TYPES], ["ambient_sfx", "instrumental", "song"])
        for old, new in ((["ambient_sfx", "instrumental"], "instrumental"), (["song", "ambient_sfx"], "song"),
                         (["animal_sfx"], "ambient_sfx"), (["ambient_sfx", "animal_sfx"], "ambient_sfx"),
                         ("动物音效", "ambient_sfx"), ("带人声歌曲", "song"), ("纯器乐", "instrumental"),
                         ([], "instrumental"), ("??", "instrumental")):
            self.assertEqual(so.normalize_type(old), new, old)
        self.assertEqual(so.type_of({"types": ["instrumental", "song"]}), "song")
        self.assertEqual(so.type_of({"type": "ambient_sfx", "types": ["song"]}), "ambient_sfx")  # 新字段优先
        a = sm.normalize_analysis({"types": ["ambient_sfx", "song"]}, sm.plan_coverage(SCENES, 0, 1, _dur))
        self.assertEqual(a["type"], "song")
        self.assertNotIn("types", a)
        self.assertIn("animals in the scene", so.TYPE_HINTS["ambient_sfx"])
        self.assertIn("carriages", so.TYPE_HINTS["ambient_sfx"])

    def test_strata_asks_for_exactly_one_type_and_summary(self):
        self.assertIn('"type": "exactly one of: ambient_sfx, instrumental, song (step 1)"', sm.STRATA_SYSTEM)  # t485u
        self.assertIn('"summary"', sm.STRATA_SYSTEM)  # t485u: expression → summary
        self.assertIn("Allowed type (choose exactly one)", so.strata_options_text())
        self.assertIn("Allowed tempo: slow | moderate | fast", so.strata_options_text())


class ExtraDropdownTest(unittest.TestCase):
    # t485u: 副气氛 / 强度没了；气氛和两级选项合并成一个下拉框
    def test_display_round_trip(self):
        for key in ("type", "tempo", "vocal_language") + so.MERGED_KEYS:
            vals = so.display_values(key, {"vocal_language": "Cantonese"})
            self.assertTrue(vals, key)
            for label in vals:
                self.assertEqual(so.display(key, so.from_display(key, label)), label, (key, label))
        self.assertEqual(so.from_display("mood", "Calm & soothing / 舒缓宁静"), "Calm & soothing / 舒缓宁静")
        self.assertEqual(so.from_display("tempo", "快 fast"), "fast")
        for gone in ("secondary_mood", "intensity", "atmosphere"):
            self.assertNotIn(gone, so.FIELD_KEYS)

    def test_set_extra_choices_update_json_and_phrase(self):
        plan = sm.plan_coverage(SCENES, 0, 2, _dur)
        a = _a(plan, type="instrumental")
        p0 = _p(a, plan)
        self.assertIn("Tempo: slow, 50–65 BPM.", p0)
        self.assertNotIn("ntensity", p0)
        a1 = sm.normalize_analysis(so.set_choice(a, "tempo", "fast"), plan)
        self.assertEqual((a1["tempo"], a1["bpm"]), ("fast", so.TEMPO_BPM["fast"]))
        self.assertIn("Tempo: fast, 112–136 BPM.", _p(a1, plan))
        a3 = sm.normalize_analysis(so.set_choice(a, "mood", "Eerie & horror / 阴森恐怖"), plan)
        self.assertEqual(a3["mood"], "Eerie & horror / 阴森恐怖")
        self.assertIn("Mood: eerie and frightening", _p(a3, plan))
        self.assertTrue(all(d["mood"] != "calm" for d in a3["development"]))  # 原来是旧气氛的段也换了
        a5 = sm.normalize_analysis(so.set_choice(dict(a, type="song"), "vocal_language", "Cantonese"), plan)
        self.assertIn("lyrics sung in Cantonese", _p(a5, plan))


class PromptMapTest(unittest.TestCase):
    def setUp(self):
        self.plan = sm.plan_coverage(SCENES, 0, 2, _dur)

    def test_every_dropdown_has_its_phrase(self):
        for k in so.FIELD_KEYS + ("summary", "lyrics"):
            self.assertIn(k, sm.PROMPT_MAP)
        a = _a(self.plan, type="instrumental")
        p = _p(a, self.plan)
        o = so.options()
        for key in ("melody", "rhythm", "structure", "instruments"):  # t485u: 换一项：只有它那一句跟着变
            other = next(c for c in o[key] if c != a[key])
            b = sm.normalize_analysis(so.set_choice(a, key, other), self.plan)
            q = _p(b, self.plan)
            old, new = so.SENTENCES[key][a[key]], so.SENTENCES[key][other]
            self.assertIn(new, q)
            self.assertEqual(p.replace(old, new), q, key)

    def test_summary_section_per_type(self):
        for kind, label in (("ambient_sfx", "What these sounds underscore: "),
                            ("instrumental", "What the music underscores: "),
                            ("song", "What the song expresses: ")):
            a = _a(self.plan, type=kind, summary="a lonely scholar drifting toward fate")
            p = _p(a, self.plan)
            body, sep, extra = p.partition("\n\n\n")  # t485u: 结构那段后空两行
            self.assertTrue(sep, kind)
            self.assertEqual(extra, label + "a lonely scholar drifting toward fate")
            self.assertIn("end cleanly at 7.8 seconds", body)
            self.assertLessEqual(len(p), sm.SUNO_PROMPT_MAX)

    def test_summary_fallback_from_scenes(self):
        a = _a(self.plan, type="instrumental")
        self.assertTrue(a["summary"].startswith("the scenes: 月夜江上"))
        a2 = _a(self.plan, type="instrumental", expression="Calm night before arrival.")  # 旧记录的 expression
        self.assertEqual(a2["summary"], "Calm night before arrival.")
        self.assertNotIn("expression", a2)
        self.assertIn("What the music underscores: the scenes: 月夜江上", _p(dict(a, summary=""), self.plan))

    def test_ambient_has_animals_and_vehicles(self):
        p = _p(_a(self.plan, type="ambient_sfx"), self.plan)
        self.assertIn("Sounds: wind, water lapping, horse neighing, cart wheels", p)
        self.assertIn("the animals and vehicles the scene calls for", p)

    def test_song_with_lyrics(self):
        lyr = "[Verse]\n江风吹动旧衣袖\n月色照我独行舟\n\n[Chorus]\n渡口灯火在前头"
        a = _a(self.plan, type="song", summary="gist")
        p = _p(a, self.plan, lyrics=lyr)
        self.assertIn("using exactly the lyrics given below", p)
        # t485u: 摘要在前，歌词跟在摘要后面
        self.assertTrue(p.endswith("\n\n\nWhat the song expresses: gist"
                                   "\n\nLyrics (sing these words in Chinese (Mandarin)):\n" + lyr))
        self.assertLessEqual(len(p), sm.SUNO_LIMITS["songs"])
        new, n = sm.sync_prompt_seconds(p, 20.0)
        self.assertGreaterEqual(n, 2)
        self.assertTrue(new.endswith(lyr))  # 改秒数不动歌词
        inst = _p(dict(a, type="instrumental"), self.plan, lyrics=lyr)  # 不是歌曲：歌词不写进去
        self.assertNotIn("Lyrics", inst)
        huge = _p(a, self.plan, lyrics="[Verse]\n" + "\n".join("长歌一曲" * 10 for _ in range(200)))
        self.assertLessEqual(len(huge), sm.SUNO_LIMITS["songs"])


class EpisodeTest(unittest.TestCase):
    def test_all_scenes_plan(self):
        p = sm.plan_coverage(SCENES, 1, sm.ALL_SCENES, _dur)
        self.assertTrue(p["episode"])
        self.assertEqual([s["index"] for s in p["segments"]], [0, 1, 2, 3])
        self.assertEqual(p["total"], round(3.8 + 8.4 + 7.0 + 5.0, 2))
        self.assertEqual([s["current"] for s in p["segments"]], [False, True, False, False])
        self.assertTrue(all(s["full"] and not s["adjustable"] for s in p["segments"]))
        self.assertEqual(sm.plan_coverage(SCENES, 1, "all", _dur)["total"], p["total"])
        self.assertEqual(sm.coverage_key(p), ["101", "102", "103", "104"])
        self.assertTrue(sm.analysis_is_stale(["102", "103"], p))
        self.assertIn("全集：第 1–4 场共 4 场，共 24.2 秒", sm.describe_coverage(p))
        rec = sm.make_record(p, {}, "P")
        self.assertEqual(rec["requested"], sm.ALL_SCENES)

    def test_compact_summaries_for_strata(self):
        many = [{"id": i, "visual": "场景" * 400, "speak_action": "<1> 说话" * 50} for i in range(80)]
        p = sm.plan_coverage(many, 5, sm.ALL_SCENES, lambda sc: (10.0, "media"))
        u = sm.build_analysis_input(p, "中国", "明朝")
        self.assertIn("80 scenes = the whole episode", u)
        self.assertIn("(current scene)", u)
        self.assertNotIn("\nVisual: ", u)  # 不是每场整段发
        scene_lines = [ln for ln in u.split("\n") if re.match(r"\[\d+\] ", ln)]
        self.assertEqual(len(scene_lines), 80)
        self.assertLessEqual(sum(len(x) for x in scene_lines), sm.EPISODE_TEXT_BUDGET + 80 * 60)
        a = sm.normalize_analysis({"mood": "calm"}, p)
        self.assertEqual(len(a["development"]), 80)
        prompt = sm.build_suno_prompt(a, p, "中国", "明朝")
        dev = re.search(r"Mood development: (.*?)\.", prompt)
        self.assertTrue(dev is None or dev.group(1).count("→") < sm.DEV_MAX_RANGES)
        self.assertLessEqual(len(prompt), sm.SUNO_PROMPT_MAX)
        self.assertIn("end cleanly at 800 seconds", prompt)

    def test_compact_development(self):
        dev = [{"start": i, "end": i + 1, "mood": m, "intensity": 2, "note": "x"}
               for i, m in enumerate(["calm", "calm", "sad", "sad", "tense", "calm", "joyful", "sad", "horror", "calm"])]
        out = sm.compact_development(dev)
        self.assertLessEqual(len(out), sm.DEV_MAX_RANGES)
        self.assertEqual((out[0]["start"], out[-1]["end"]), (0, 10))
        self.assertEqual(sm.compact_development(dev[:3]), dev[:3])  # 少的不动


class LyricsTest(unittest.TestCase):
    def test_plan_by_structure_and_seconds(self):
        lp = sm.lyrics_plan({"structure": "Contrast & Duality / 对比转折"}, 60)
        self.assertEqual(lp["sections"], ["Verse", "Chorus", "Bridge", "Chorus"])
        self.assertEqual(sm.lyrics_plan({"structure": "Build & Evolve"}, 20)["sections"], ["Verse", "Pre-Chorus"])
        self.assertEqual(sm.lyrics_plan({}, 8)["sections"], ["Verse"])
        self.assertEqual(sm.lyrics_plan({}, 45)["lines"], 10)

    def test_write_lyrics(self):
        plan = sm.plan_coverage(SCENES, 0, 2, _dur)
        a = _a(plan, type="song", structure="Resolution & Return", summary="longing for home")
        seen = {}

        def ask(system, user):
            seen.update(s=system, u=user)
            return "```\nLyrics:\n[Verse]\n江风吹衣袖  \n\n\n\n[Chorus]\n灯火照归舟\n```"
        lyr, why, ok = sm.write_lyrics(a, plan, "中国", "明朝", {"stage": "红楼梦"}, ask=ask)
        self.assertTrue(ok)
        self.assertEqual(lyr, "[Verse]\n江风吹衣袖\n\n[Chorus]\n灯火照归舟")
        self.assertIn("2 行", why)
        for frag in ("Language of the lyrics: Chinese (Mandarin)", "Song length: 7.8 seconds",
                     "Sections in this order: [Verse]\n", "about 2 sung lines",
                     "longing for home", "Story stage: 红楼梦", "月夜江上"):
            self.assertIn(frag, seen["u"])
        self.assertIn("section tag in square brackets", seen["s"])
        bad, why2, ok2 = sm.write_lyrics(a, plan, ask=lambda s, u: (_ for _ in ()).throw(TimeoutError("x")))
        self.assertEqual((bad, ok2), ("", False))
        self.assertIn("写歌词失败", why2)
        self.assertFalse(sm.write_lyrics(a, plan, ask=lambda s, u: "[Verse]\n[Chorus]")[2])
        rec = sm.make_record(plan, a, "P", lyrics=" " + lyr + " ")
        self.assertEqual(rec["lyrics"], lyr)


# ---------------- 假的 tkinter：跑窗口的真代码，不开窗口 ----------------

class _Reg:
    widgets = []
    answers = []  # _ask_buttons 依次点哪个按钮（None = 关掉问话框）


class _TclError(Exception):
    pass


class _Var:
    def __init__(self, master=None, value=None):
        self.v = value

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class _Widget:
    def __init__(self, master=None, **kw):
        self.master, self.kw, self.mgr, self.binds, self.flags = master, dict(kw), "", {}, set()
        self.after_q = getattr(master, "after_q", None) if master is not None else None
        _Reg.widgets.append(self)
        if kw.get("textvariable") is None and "text" in kw:
            self.text = kw["text"]

    def pack(self, **kw):
        self.mgr = "pack"
        self.geo = kw

    grid = pack

    def pack_forget(self):
        self.mgr = ""

    def winfo_manager(self):
        return self.mgr

    def config(self, **kw):
        self.kw.update(kw)

    configure = config

    def cget(self, k):
        return self.kw.get(k)

    def bind(self, seq, fn):
        self.binds[seq] = fn

    def state(self, flags=None):
        for f in flags or []:
            (self.flags.discard(f[1:]) if f.startswith("!") else self.flags.add(f))
        return tuple(self.flags)

    def enabled(self):
        return "disabled" not in self.flags

    def focus_set(self):
        pass

    def shown(self):
        w = self
        while w is not None:
            if isinstance(w, _Toplevel):
                return True
            if not w.mgr:
                return False
            w = w.master
        return True


class _Toplevel(_Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.after_q = [] if not isinstance(master, _Toplevel) else master.after_q
        self.first = len(_Reg.widgets)
        self.destroyed = False

    def title(self, *a):
        if a:
            self.ttl = a[0]

    def transient(self, *_a):
        pass

    resizable = geometry = grab_set = transient

    def after(self, _ms, fn):
        self.after_q.append(fn)

    def focus_get(self):
        return None

    def destroy(self):
        self.destroyed = True

    def wait_window(self, win):
        ans = _Reg.answers.pop(0) if _Reg.answers else None
        if ans is None:
            return
        btn = next((w for w in _Reg.widgets[win.first:] if isinstance(w, _Button) and w.kw.get("text") == ans), None)
        if btn is None:
            raise AssertionError(f"问话框里没有「{ans}」：" + str([w.kw.get("text") for w in _Reg.widgets[win.first:]
                                                                if isinstance(w, _Button)]))
        btn.kw["command"]()


class _Button(_Widget):
    pass


class _Combobox(_Widget):
    def get(self):
        return self.kw["textvariable"].get()


class _Text(_Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.content = ""

    def get(self, _a, _b=None):
        return self.content + "\n"

    def delete(self, _a, _b=None):
        self.content = ""

    def insert(self, _i, text):
        self.content = str(text) + self.content


def _fake_tk():
    tk = types.ModuleType("tkinter")
    for name in ("X", "Y", "BOTH", "LEFT", "RIGHT", "TOP", "W", "E", "N", "S", "WORD"):
        setattr(tk, name, name.lower())
    tk.END = "end"
    tk.TclError = _TclError
    tk.Toplevel, tk.StringVar, tk.IntVar, tk.BooleanVar = _Toplevel, _Var, _Var, _Var
    tk.Text, tk.Entry = _Text, type("Entry", (_Widget,), {})
    ttk = types.ModuleType("tkinter.ttk")
    ttk.Frame = ttk.Label = type("W", (_Widget,), {})
    ttk.Button, ttk.Combobox, ttk.Entry, ttk.Radiobutton = _Button, _Combobox, tk.Entry, type("Radiobutton", (_Widget,), {})
    ttk.Checkbutton = type("Checkbutton", (_Widget,), {})
    st = types.ModuleType("tkinter.scrolledtext")
    st.ScrolledText = _Text
    mb = types.ModuleType("tkinter.messagebox")
    mb.calls = []
    for fn in ("showwarning", "showinfo", "showerror", "askyesno"):
        setattr(mb, fn, lambda *a, _fn=fn, **k: mb.calls.append((_fn, a)))
    tk.ttk, tk.scrolledtext, tk.messagebox = ttk, st, mb
    return tk


class _SyncThread:
    def __init__(self, target=None, daemon=None):
        self.target = target

    def start(self):
        self.target()


def _load_dialog(tk):
    mods = {"tkinter": tk, "tkinter.ttk": tk.ttk, "tkinter.scrolledtext": tk.scrolledtext,
            "tkinter.messagebox": tk.messagebox}
    with mock.patch.dict(sys.modules, mods):
        spec = importlib.util.spec_from_file_location("_t482u_dialog", os.path.join(ROOT, "gui", "sfx_music_dialog.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    mod.threading = types.SimpleNamespace(Thread=_SyncThread)
    return mod


REPLY = dict(BASE, type="instrumental", expression="a quiet night journey", melody="Atmospheric",
             melody_style="Ambient", structure="Build & Evolve", structure_style="Layer by layer")


class DialogSmokeTest(unittest.TestCase):
    def setUp(self):
        _Reg.widgets, _Reg.answers = [], []
        self.tk = _fake_tk()
        self.mod = _load_dialog(self.tk)
        self.asks = []
        self.saved = 0

    def ask(self, system, user):
        self.asks.append(user)
        if "Language of the lyrics" in user:
            return "[Verse]\n江风吹衣袖\n\n[Chorus]\n灯火照归舟"
        return json.dumps(REPLY)

    def _open(self, scenes, idx=0):
        def saved():
            self.saved += 1
        dlg = self.mod.open_sfx_music_dialog(
            None, scenes, idx, duration_of=_dur, get_place=lambda: ("中国", "明朝"),
            on_saved=saved, ask=self.ask, suno_generate=lambda *a, **k: [], media_dir="",
            get_stage=lambda: {"stage": "红楼梦"})
        self.dlg = dlg
        return dlg

    def pump(self):
        n = 0
        while self.dlg.after_q and n < 50:
            self.dlg.after_q.pop(0)()
            n += 1

    def w(self, cls, **match):
        return [x for x in _Reg.widgets if isinstance(x, cls) and all(x.kw.get(k) == v for k, v in match.items())]

    def combo_after(self, label):
        i = next(i for i, x in enumerate(_Reg.widgets) if x.kw.get("text") == label)
        return next(x for x in _Reg.widgets[i:] if isinstance(x, _Combobox))

    def texts(self):
        return [x for x in _Reg.widgets if isinstance(x, _Text) and x.master is not None and
                not isinstance(x.master, _Toplevel) or isinstance(x, _Text)]

    def boxes(self):
        ts = [x for x in _Reg.widgets if isinstance(x, _Text)]
        return {"ana": ts[0], "prompt": ts[1], "lyrics": ts[2]}

    def select(self, combo, label):
        self.assertIn(label, list(combo.kw.get("values") or []))
        combo.kw["textvariable"].set(label)
        combo.binds["<<ComboboxSelected>>"](None)
        self.pump()

    def test_layout_and_full_flow(self):
        scenes = [dict(s) for s in SCENES]
        _Reg.answers = ["1 本场"]  # 打开时问覆盖：选 1 本场
        self._open(scenes)
        self.pump()
        b = self.boxes()
        # 没有分析 → 自动 Strata → 提示不空
        self.assertEqual(len(self.asks), 1)
        self.assertIn("instrumental clip", b["prompt"].content)
        self.assertIn("\n\nWhat the music underscores: a quiet night journey", b["prompt"].content)
        btn_texts = [x.kw.get("text") for x in self.w(_Button)]
        for gone in ("Strata 分析并出提示", "按分析重拼"):
            self.assertNotIn(gone, btn_texts)
        for there in ("生成 (Suno)", "下载最新 2 个", "保存", "生成歌词", "关闭", "−", "+"):
            self.assertIn(there, btn_texts)
        labels = [x.kw.get("text") or "" for x in _Reg.widgets]
        self.assertFalse(any("调整最后一场秒数" in t for t in labels))
        self.assertFalse(any(t.startswith("Suno：") for t in labels))
        cover = self.combo_after("覆盖：")
        self.assertEqual(list(cover.kw["values"]), ["1 本场", "本场 + 下一场前 4 秒", "本场、下一场 + 第三场前 4 秒",
                                                    "全集（4 场）"])
        part_name = next(x for x in _Reg.widgets if x.kw.get("text", None) is not None and x.master is not None
                         and isinstance(x.master, _Widget) and x.master.master is cover.master
                         and not isinstance(x, (_Button, _Combobox)))
        part_row = part_name.master
        self.assertIs(part_row.master, cover.master)  # 秒数控件在第 1 行
        self.assertFalse(part_row.mgr)  # 1 本场：不显示
        # t483u: 蓝色覆盖说明在第 1 行（覆盖下拉框后面），没有第 2 行；地域 · 时代 · 舞台 / 配乐表在标题里
        blue = next(x for x in _Reg.widgets if x.kw.get("foreground") == "#1a5fb4")
        self.assertIs(blue.master, cover.master)
        self.assertGreater(_Reg.widgets.index(blue), _Reg.widgets.index(cover))
        self.assertTrue(blue.kw["text"].startswith("第 1 场全部 3.8 秒"))
        self.assertFalse(any(t.startswith("地域") or "配乐表" in t for t in labels))
        cfg = sys.modules["utility.sfx_music_config"]
        self.assertEqual(self.dlg.ttl, "音效：第 1 场起（中国·明朝·红楼梦｜配乐表：中国·"
                         + {"ancient": "古代", "modern": "近现代"}.get(cfg.era_kind("明朝"), "时代未选") + "）")
        # t485u: 选项 3×3：类型 内容 气氛 / 旋律 律动 速度 / 结构 乐器 语言；标签都是两个字 + 全角冒号
        type_box = self.combo_after("类型：")
        self.assertEqual(list(type_box.kw["values"]), ["环境音效", "纯器乐", "带人声歌曲"])
        grid = sorted(((x.geo["row"], x.geo["column"]), _Reg.widgets[_Reg.widgets.index(x) - 1].kw.get("text"))
                      for x in self.w(_Combobox) if x.master is type_box.master)
        self.assertEqual([t for _p, t in grid], ["类型：", "内容：", "气氛：", "旋律：", "律动：", "速度：",
                                                 "结构：", "乐器：", "语言："])
        self.assertEqual(max(p[0] for p, _t in grid), 2)  # 3 行
        self.assertFalse(self.combo_after("语言：").enabled())  # 不是歌曲：语言变灰
        self.assertEqual(type_box.get(), "纯器乐")
        lyr_btn = self.w(_Button, text="生成歌词")[0]
        self.assertFalse(lyr_btn.enabled())
        self.assertTrue(b["lyrics"].shown())  # t483u: 歌词框一直显示（空着）
        self.assertEqual(b["lyrics"].content, "")
        b["lyrics"].content = "[Verse]\n不该写进去"  # 纯器乐：手写的歌词不进提示
        b["lyrics"].binds["<FocusOut>"](None)
        self.assertNotIn("不该写进去", b["prompt"].content)
        b["lyrics"].content = ""
        b["lyrics"].binds["<FocusOut>"](None)

        # 改覆盖 → 自动重新分析；第 2 场用 − [秒] + 出现在第 1 行右边
        self.select(cover, "本场 + 下一场前 4 秒")
        self.assertEqual(len(self.asks), 2)
        self.assertTrue(part_row.mgr)
        self.assertEqual(part_name.kw.get("text"), "第 2 场用：")
        self.assertIn("end cleanly at 7.8 seconds", b["prompt"].content)
        part_box = next(x for x in self.w(_Combobox) if x.master is part_row)
        self.select(part_box, "前 6 秒")  # 只改秒数：不重新分析
        self.assertEqual(len(self.asks), 2)
        self.assertIn("end cleanly at 9.8 seconds", b["prompt"].content)

        # 全集：不显示秒数控件，分析全部场
        self.select(cover, "全集（4 场）")
        self.assertEqual(len(self.asks), 3)
        self.assertFalse(part_row.mgr)
        self.assertIn("4 scenes = the whole episode", self.asks[-1])
        self.assertIn("end cleanly at 24.2 seconds", b["prompt"].content)

        # 下拉框改了 → JSON 和提示跟着变，不问 Strata
        tempo = self.combo_after("速度：")
        self.select(tempo, "快 fast")
        self.assertEqual(len(self.asks), 3)
        self.assertEqual(json.loads(b["ana"].content)["tempo"], "fast")
        self.assertIn("Tempo: fast, 112–136 BPM", b["prompt"].content)
        melody = self.combo_after("旋律：")
        other = next(v for v in melody.kw["values"] if v != melody.get())
        self.select(melody, other)
        self.assertEqual(json.loads(b["ana"].content)["melody"], other)
        self.assertIn(so.SENTENCES["melody"][other], b["prompt"].content)

        # 类型 → 带人声歌曲：歌词框、生成歌词出现；生成歌词 → 写进提示并存档
        self.select(type_box, "带人声歌曲")
        self.assertEqual(json.loads(b["ana"].content)["type"], "song")
        self.assertTrue(b["lyrics"].shown())
        self.assertTrue(lyr_btn.enabled())
        self.assertIn("\n\n\nWhat the song expresses: a quiet night journey", b["prompt"].content)
        self.assertTrue(self.combo_after("语言：").enabled())
        lyr_btn.kw["command"]()
        self.pump()
        self.assertEqual(b["lyrics"].content, "[Verse]\n江风吹衣袖\n\n[Chorus]\n灯火照归舟")
        self.assertIn("Lyrics (sing these words in Chinese (Mandarin)):\n[Verse]", b["prompt"].content)
        self.assertEqual(scenes[0][sm.SFX_META_KEY]["lyrics"], b["lyrics"].content)
        self.assertEqual(scenes[0][sm.SFX_META_KEY]["type"], "song")
        self.assertGreaterEqual(self.saved, 1)
        # 环境音效：音乐类下拉框变灰；歌词框还在但歌词不进提示
        self.select(type_box, "环境音效")
        self.assertTrue(b["lyrics"].shown())
        self.assertNotIn("Lyrics", b["prompt"].content)
        self.assertFalse(melody.enabled())
        self.assertFalse(lyr_btn.enabled())

        # JSON 框手改 → 点别处（失去焦点）按它重拼；不是 JSON 就不采用
        data = json.loads(b["ana"].content)
        data["summary"] = "the storm before the dawn"
        b["ana"].content = json.dumps(data, ensure_ascii=False)
        b["ana"].binds["<FocusOut>"](None)
        self.assertIn("What these sounds underscore: the storm before the dawn", b["prompt"].content)
        before = b["prompt"].content
        b["ana"].content = "{oops"
        b["ana"].binds["<FocusOut>"](None)
        self.assertEqual(b["prompt"].content, before)
        self.assertEqual(len(self.asks), 4)  # 只有 3 次分析 + 1 次歌词

    def test_reopen_asks_reanalyse_or_keep(self):
        scenes = [dict(s) for s in SCENES]
        _Reg.answers = ["本场 + 下一场前 4 秒"]
        self._open(scenes)
        self.pump()
        self.w(_Button, text="保存")[0].kw["command"]()
        rec = scenes[0][sm.SFX_META_KEY]
        self.assertEqual((rec["requested"], rec["analysis_coverage"]), (2, ["101", "102"]))
        n = len(self.asks)
        _Reg.widgets, _Reg.answers = [], ["本场 + 下一场前 4 秒", "沿用"]
        self._open(scenes)
        self.pump()
        self.assertEqual(len(self.asks), n)  # 沿用：不问 Strata
        b = self.boxes()
        self.assertTrue(b["prompt"].content)
        self.assertEqual(self.combo_after("覆盖：").get(), "本场 + 下一场前 4 秒")  # 默认上次的
        _Reg.widgets, _Reg.answers = [], ["本场 + 下一场前 4 秒", "重新分析"]
        self._open(scenes)
        self.pump()
        self.assertEqual(len(self.asks), n + 1)

    def test_default_cover_and_old_record_migration(self):
        scenes = [dict(s) for s in SCENES]
        plan = sm.plan_coverage(scenes, 0, 1, _dur)
        old = sm.make_record(plan, dict(BASE, types=["ambient_sfx", "song"]), "OLD PROMPT")
        old.pop("type")
        old["types"] = ["ambient_sfx", "song"]
        scenes[0][sm.SFX_META_KEY] = old
        _Reg.answers = [None, "沿用"]  # 关掉覆盖问话框 = 不变
        self._open(scenes)
        self.pump()
        self.assertEqual(self.combo_after("覆盖：").get(), "1 本场")
        type_box = next(x for x in self.w(_Combobox) if list(x.kw.get("values") or []) == ["环境音效", "纯器乐", "带人声歌曲"])
        self.assertEqual(type_box.get(), "带人声歌曲")  # 旧 types 有歌曲 → 歌曲
        self.assertEqual(self.boxes()["prompt"].content, "OLD PROMPT")  # 沿用：存档提示不动
        self.assertEqual(self.asks, [])
        _Reg.widgets, _Reg.answers = [], [None]
        self._open([dict(s) for s in SCENES])
        self.assertEqual(self.combo_after("覆盖：").get(), "本场 + 下一场前 4 秒")  # 新的默认


class SourceTest(unittest.TestCase):
    def test_removed_and_added(self):
        d = _src("gui/sfx_music_dialog.py")
        for gone in ("按 −/+ 调整最后一场秒数", 'text="Strata 分析并出提示"', 'text="按分析重拼"', "mode_box",
                     "place_row", "cov_row", "_show_lyrics", "地域 · 时代 · 舞台："):
            self.assertNotIn(gone, d)
        for frag in ('text="生成歌词"', "sm.write_lyrics(", 'ana_box.bind("<FocusOut>", _on_json_edit)',
                     "part_row.pack(side=tk.RIGHT, before=cover_lbl)", "sm.ALL_SCENES", "_labels = dict(so.FIELDS)",
                     "music_keys = so.MUSIC_KEYS", "return sm.SUNO_MODE_SONGS"):
            self.assertIn(frag, d)
        self.assertNotIn("lyric", _src("utility/suno_cdp.py").lower())  # Suno 那边没有歌词栏：歌词写在提示里


if __name__ == "__main__":
    unittest.main()
