# -*- coding: utf-8 -*-
"""t518u offline tests: Story-level SUNO redesign, auto-mapping, mocked LLMs, persistence, and withdrawn Tk smoke."""
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from utility import story_suno as ss

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _close_tk_root(root):
    """Destroy a test root cleanly: stop pending timers, flush idle work, drop the default root."""
    import threading
    import tkinter as tk

    for th in threading.enumerate():
        if th is not threading.current_thread() and th.name.startswith("story-suno-"):
            th.join(timeout=5.0)
    try:
        pending = root.tk.splitlist(root.tk.call("after", "info"))
    except Exception:
        pending = ()
    for aid in pending:
        try:
            root.after_cancel(aid)
        except Exception:
            pass
    try:
        root.update_idletasks()
    except Exception:
        pass
    try:
        root.destroy()
    except Exception:
        pass
    if getattr(tk, "_default_root", None) is root:
        tk._default_root = None


class StorySunoLogicTest(unittest.TestCase):
    def test_options_match_decisions(self):
        self.assertEqual(
            ss.AREA_OPTIONS,
            ("大陆", "香港", "台湾", "日本", "韩国", "亚洲", "欧洲", "古韵·世界", "美国", "中南美", "澳洲", "现代引领", "电影/氛围"),
        )
        self.assertNotIn("海岛", ss.AREA_OPTIONS)
        self.assertEqual(len(ss.STYLE_OPTIONS), 81)
        self.assertEqual(len(ss.STYLE_OPTIONS), len(set(ss.STYLE_OPTIONS)))
        named = {
            "大陆": ["江南", "西北", "云南少数民族", "新疆（大漠）", "蒙古（草原）", "东北",
                   "湖南小调", "洞庭湖（湖泊）", "西藏", "古风", "中国风", "戏腔·黄梅戏", "戏腔·京剧"],
            "香港": ["武侠音乐", "港乐日流（日语翻唱）", "粤语励志/摇滚", "经典粤语情歌"],
            "台湾": ["台湾情感歌曲（含小调）", "都会叙事抒情（李宗盛流派）", "校园民歌"],
            "日本": ["日本传统/古风", "昭和歌谣", "青年励志/日系摇滚", "城市流行（City Pop）", "日本现代/动漫"],
            "韩国": ["韩国传统", "韩国演歌（Trot）", "经典韩式抒情（80–90年代）", "现代 K-Pop"],
            "亚洲": ["泰国", "印度", "印尼/马来"],
            "欧洲": ["俄罗斯", "意大利", "欧洲古典", "西班牙", "爱尔兰/凯尔特"],
            "古韵·世界": ["埃及", "非洲草原", "西非古韵", "北非·摩洛哥", "中东·阿拉伯", "波斯", "土耳其"],
            "美国": ["美国民谣（综合）", "美国西部牛仔", "美国爵士", "夏威夷", "灵魂乐 / R&B", "流行舞曲 / 迪斯科", "流行抒情", "现代流行", "独立流行", "电影动画歌曲"],
            "中南美": ["拉丁/加勒比", "巴西", "阿根廷探戈"],
            "澳洲": ["太平洋岛屿"],
            "现代引领": ["电子/电音", "激烈律动", "宇宙/科技感", "嘻哈说唱", "Trap"],
            "电影/氛围": ["电影史诗", "风光/广阔自然", "人间烟火/日常细腻",
                      "Relax/休闲度假", "节日气氛", "清新自然/小桥流水", "治愈/新世纪", "通用现代"],
        }
        for area, styles in named.items():
            for st in styles:
                self.assertIn(st, ss.styles_of_area(area), f"{area}/{st}")
        self.assertEqual(ss.VOCAL_OPTIONS, ("自动", "男声", "女声", "男女对唱", "纯音乐"))
        self.assertEqual(ss.LLM_KEYS, ("manual", "gemini", "grok", "deepseek", "strata"))
        self.assertEqual(len(ss.EMOTION_OPTIONS_V2), 22)
        self.assertEqual(len(ss.LAYERING_OPTIONS), 11)
        self.assertIn("故事情感", ss.LAYERING_OPTIONS)
        self.assertIn("唐诗体", ss.LAYERING_OPTIONS)
        for st in ss.STYLE_OPTIONS:
            info = ss._STYLE_INFO[st]
            self.assertTrue(2 <= len(info["main_zh"].split("、")) <= 4, st)
            self.assertIn(info["aux"], ss.AUX_OPTIONS, st)
            self.assertTrue(3 <= len(info["rhythms"]) <= 5, st)
            for r in info["rhythms"]:
                self.assertIn(r, ss.RHYTHM_CATALOG)
            choices = ss.rhythm_choices_for_style(st)
            self.assertEqual(tuple(choices[:len(info["rhythms"])]), tuple(info["rhythms"]))
            self.assertEqual(set(choices), set(ss.RHYTHM_OPTIONS_V2))

    def test_all_auto_mapping_combinations(self):
        count = 0
        for st in ss.STYLE_OPTIONS:
            for emo in ss.EMOTION_OPTIONS_V2:
                auto_r = ss.auto_rhythm_for(st, emo)
                self.assertIn(auto_r, ss.style_rhythms(st))
                self.assertIn(ss.auto_layering_for(emo), ss.LAYERING_OPTIONS)
                for rhy in ss.RHYTHM_OPTIONS_V2:  # cross-style rhythms allowed
                    for lay in ss.LAYERING_OPTIONS:
                        arr = ss.compute_auto_arrangement_v2(st, emo, rhy, lay)
                        count += 1
                        for k in ss.ARRANGEMENT_FIELDS:
                            self.assertTrue(arr.get(k), f"missing {k} for {st}/{emo}/{rhy}/{lay}")
                        for part in ("front", "back"):
                            bpm = [int(x) for x in arr[part + "_bpm"].split("-")]
                            self.assertEqual(len(bpm), 2)
                            self.assertLess(bpm[0], bpm[1])
                            inst = [x.strip() for x in ss.segment_instruments_english(arr[part + "_instruments"]).split(",")]
                            inst += [x.strip() for x in ss.segment_instruments_english(arr[part + "_aux"]).split(",") if x.strip()]
                            self.assertGreaterEqual(len(inst), 2)
                            self.assertEqual(len(inst), len(set(inst)))
                            self.assertFalse(any("choir" in x.lower() or "vocal" in x.lower() for x in inst))
                        self.assertIn(ss._STYLE_INFO[st]["melody"], arr["front_melody"])
                        self.assertIn(st, arr["summary_zh"])
        self.assertEqual(
            count,
            len(ss.STYLE_OPTIONS) * len(ss.EMOTION_OPTIONS_V2) * len(ss.RHYTHM_OPTIONS_V2) * len(ss.LAYERING_OPTIONS),
        )
        # edited instruments flow into the arrangement (Chinese names translated)
        arr = ss.compute_auto_arrangement_v2("江南", "平静", "丝竹行板", "平稳贯穿", "古筝、箫", "无")
        self.assertEqual(arr["front_instruments"], "古筝、箫")

    def test_prompts_cover_every_style(self):
        rec_system, _ = ss.build_recommend_prompts("一段故事")
        for area in ss.AREA_OPTIONS:
            self.assertIn(area, rec_system)
        for key in ("layering", "main_instruments", "aux"):
            self.assertIn(key, rec_system)
        for st in ss.STYLE_OPTIONS:
            info = ss._STYLE_INFO[st]
            self.assertIn(st, rec_system)
            area = ss.STYLE_AREA[st]
            rhy = ss.style_rhythms(st)[0]
            for emo in ("平静", "平静→喜乐爆发"):
                for lay in ss.LAYERING_OPTIONS:
                    arr = ss.compute_auto_arrangement_v2(st, emo, rhy, lay, vocal="纯音乐")
                    sys_p, usr_p = ss.build_generate_prompts(
                        "一段故事", area, emo, rhy, "中文", "纯音乐", arr,
                        music_style=st, layering=lay,
                    )
                    self.assertIn(info["en_style"], sys_p)
                    self.assertIn(info["en_style"], usr_p)
                    self.assertIn(f"风格：{st}", usr_p)
                    self.assertIn(f"层次：{lay}", usr_p)
                    self.assertIn("Instrumental, no vocals", sys_p)
                    self.assertIn("no choir", sys_p)
        rec = ss.parse_recommend_response(json.dumps(
            {"region": "澳洲", "style": "太平洋岛屿", "emotion": "神秘→壮阔", "rhythm": "大溪地快舞",
             "layering": "逐层递进", "vocal": "女声", "main_instruments": "尤克里里", "aux": "打击乐"},
            ensure_ascii=False))
        self.assertEqual((rec["region"], rec["music_style"], rec["rhythm"], rec["layering"]),
                         ("澳洲", "太平洋岛屿", "大溪地快舞", "故事叙事"))
        self.assertTrue(rec["main_instruments"].startswith("尤克里里"))
        self.assertEqual(rec["aux"], "打击乐")
        # style outside the given area, and area only
        rec = ss.parse_recommend_response(json.dumps({"region": "中南美"}, ensure_ascii=False))
        self.assertEqual((rec["region"], rec["music_style"]), ("中南美", "拉丁/加勒比"))

    def test_migration_of_old_saved_values(self):
        expect = {
            "中国": ("大陆", "中国传统"), "港风": ("香港", "经典粤语情歌"), "日本": ("日本", "日本传统/古风"),
            "阿拉伯": ("古韵·世界", "中东·阿拉伯"), "西洋古典": ("欧洲", "欧洲古典"), "通用现代": ("电影/氛围", "通用现代"),
            "中国江南": ("大陆", "江南"), "韩国": ("韩国", "韩国传统"), "西藏": ("大陆", "西藏"),
            "新疆": ("大陆", "新疆（大漠）"), "蒙古": ("大陆", "蒙古（草原）"), "泰国": ("亚洲", "泰国"),
            "印度": ("亚洲", "印度"), "中东/波斯": ("古韵·世界", "波斯"), "意大利": ("欧洲", "意大利"),
            "西班牙": ("欧洲", "西班牙"), "爱尔兰/凯尔特": ("欧洲", "爱尔兰/凯尔特"),
            "美国": ("美国", "美国民谣（综合）"), "南美": ("中南美", "拉丁/加勒比"), "夏威夷": ("美国", "夏威夷"),
            "非洲": ("古韵·世界", "非洲草原"), "电影史诗": ("电影/氛围", "电影史诗"),
        }
        self.assertEqual(set(expect), set(ss.LEGACY_REGION_OPTIONS))
        for key in ss.LEGACY_REGION_OPTIONS:
            for value in (key, ss.REGION_LABELS[key]):
                row = {"suno_music": {"region": value, "emotion": "悲伤→平静/安慰", "rhythm": "宏大→有动感",
                                      "vocal": "纯音乐", "title": "旧标题", "style": "old style", "lyrics": "old\nlyrics",
                                      "arrangement": {"front_instruments": "solo harp"},
                                      "manual_fields": ["front_instruments"]}}
                loaded = ss.load_story_suno(row)
                self.assertEqual((loaded["region"], loaded["music_style"]), expect[key], value)
                self.assertEqual(loaded["emotion"], "悲伤→安慰")
                self.assertEqual(loaded["layering"], "故事情感")
                self.assertIn(loaded["rhythm"], ss.RHYTHM_CATALOG)
                self.assertEqual(loaded["arrangement"]["front_instruments"], "竖琴")
                self.assertEqual(loaded["style"], "old style")
                self.assertNotIn("schema", row["suno_music"])  # load does not rewrite stored data
                ss.save_story_suno(row, loaded)
                saved = json.loads(json.dumps(row, ensure_ascii=False))["suno_music"]
                self.assertEqual(saved["schema"], 2)
                self.assertEqual((saved["region"], saved["music_style"]), expect[key])
                self.assertEqual(saved["lyrics"], "old\nlyrics")
                again = ss.load_story_suno(row)
                for k in ("region", "music_style", "emotion", "rhythm", "layering", "main_instruments", "aux"):
                    self.assertEqual(again[k], loaded[k], k)
        # old progression rhythms fold into emotion when the old emotion was a single one
        cases = {
            ("平静", "舒缓→活泼"): ("舒缓→活泼", "故事叙事"),
            ("悲伤", "宏大→平静"): ("宏大→平静", "渐弱余韵"),
            ("欢快", "宏大→有动感"): ("平静→力量爆发", "故事情感"),
            ("平静→喜乐爆发", "舒缓→活泼"): ("平静→喜乐爆发", "故事叙事"),
            ("平静", "舒缓"): ("平静", "简单心情"),
        }
        for (oe, orr), (emo, lay) in cases.items():
            loaded = ss.load_story_suno({"suno_music": {"region": "中国", "emotion": oe, "rhythm": orr}})
            self.assertEqual((loaded["emotion"], loaded["layering"]), (emo, lay), (oe, orr))
        # unknown old values fall back safely
        loaded = ss.load_story_suno({"suno_music": {"region": "火星", "emotion": "??", "rhythm": "??"}})
        self.assertEqual((loaded["region"], loaded["music_style"]), ("大陆", "中国传统"))
        fresh = ss.load_story_suno({})
        self.assertEqual((fresh["region"], fresh["music_style"]), ("大陆", "中国传统"))

    def test_manual_override_and_restore(self):
        auto1 = ss.compute_auto_arrangement("中国", "平静→喜乐爆发", "宏大→有动感")
        edited = dict(auto1)
        edited["front_instruments"] = "solo cello, harp"
        auto2 = ss.compute_auto_arrangement("日本", "悲伤", "舒缓")
        merged = ss.merge_manual_overrides(auto2, edited, {"front_instruments"})
        self.assertEqual(merged["front_instruments"], "solo cello, harp")
        self.assertEqual(merged["back_instruments"], auto2["back_instruments"])
        self.assertEqual(merged["front_bpm"], auto2["front_bpm"])

    def test_story_content_fallbacks_and_language(self):
        self.assertEqual(ss.extract_story_content({"summary": "故事摘要", "title": "标题"}), "故事摘要")
        self.assertEqual(ss.extract_story_content({"title": "标题"}, analysis_draft="草稿分析"), "草稿分析")
        self.assertEqual(ss.extract_story_content({"analyzed_content": "分析正文", "title": "标题"}), "分析正文")
        self.assertIn("场1：开场", ss.extract_story_content({"scene_content": [{"title": "开场", "speaking": "你好"}]}))
        self.assertEqual(ss.extract_story_content({"poem": "诗句"}), "诗句")
        self.assertEqual(ss.extract_story_content({"title": "仅标题"}), "仅标题")
        self.assertEqual(ss.default_language_for_story({"language": "en"}), "English")
        self.assertEqual(ss.default_language_for_story({"speech_language": "ja"}), "日本語")
        self.assertEqual(ss.default_language_for_story({"language": "tw"}), "中文")

    def test_parse_json_preserves_newlines(self):
        fence = "`" * 3
        raw = f"""Here is the result:\n{fence}json\n{{\n  "title": "风过见光",\n  "style": "Warm 80s HK pop",\n  "lyrics": "[Verse 1]\n夜雨，霓虹\n人潮散尽"\n}}\n{fence}"""
        obj = ss.parse_json_preserve_newlines(raw)
        self.assertEqual(obj["lyrics"], "[Verse 1]\n夜雨，霓虹\n人潮散尽")
        # Also tolerate raw literal newlines inside JSON string values
        raw_lit = '{"title": "T", "style": "S", "lyrics": "[Verse 1]\n第一行\n第二行"}'.replace("\\n", "\n")
        obj2 = ss.parse_json_preserve_newlines(raw_lit)
        self.assertIn("\n", obj2["lyrics"])

    def test_recommend_and_generate_and_shorten_and_rewrite(self):
        calls = []

        def fake_caller(provider, sys_p, usr_p):
            calls.append((provider, sys_p, usr_p))
            if "music director" in sys_p:
                return json.dumps({
                    "region": "港风",
                    "emotion": "悲伤→平静/安慰",
                    "rhythm": "舒缓→活泼",
                    "vocal": "男女对唱",
                    "reason": "都市压力转暖，适合港风对唱。",
                }, ensure_ascii=False)
            if "Rewrite the given English Suno Styles" in sys_p:
                return "80s Hong Kong urban pop ballad duet with trumpet and violin, 520 chars target style."
            if "Rewrite ONLY the lyrics" in sys_p:
                return json.dumps({"lyrics": "[Verse 1]\n短句留白\n微光渐亮"}, ensure_ascii=False)
            # First generate returns over-1000 style to trigger auto-rewrite once
            return json.dumps({
                "title": "风过见光",
                "style": "A" * 1050,
                "lyrics": "[Intro - Trumpet]\n\n[Verse 1]\n夜雨霓虹\n背影微凉",
            }, ensure_ascii=False)

        rec = ss.recommend_suno_options("gemini", "城市生活压力后见到光", caller=fake_caller)
        self.assertEqual((rec["region"], rec["music_style"]), ("香港", "经典粤语情歌"))
        self.assertEqual(rec["emotion"], "悲伤→安慰")

        arr = ss.compute_auto_arrangement_v2(rec["music_style"], rec["emotion"], rec["rhythm"], rec["layering"])
        gen = ss.generate_suno_pair(
            "deepseek", "城市生活压力后见到光", rec["region"], rec["emotion"], rec["rhythm"],
            "中文", rec["vocal"], arr, caller=fake_caller,
            music_style=rec["music_style"], layering=rec["layering"],
        )
        self.assertTrue(gen["style_rewritten"])
        self.assertLessEqual(len(gen["style"]), ss.STYLE_HARD_MAX)
        self.assertIn("\n", gen["lyrics"])
        # Verify Psalm 23 few-shot examples were included
        gen_sys = calls[1][1]
        self.assertIn("幽谷生花", gen_sys)
        self.assertIn("风过见光", gen_sys)

        new_lyr = ss.rewrite_suno_lyrics(
            "strata", "城市生活", gen["style"], gen["lyrics"], "中文", "男女对唱", "更短更有诗意", caller=fake_caller
        )
        self.assertIn("短句留白\n微光渐亮", new_lyr)

    def test_instrumental_mode_prompt(self):
        arr = ss.compute_auto_arrangement_v2("欧洲古典", "平静", "古典柔板", "平稳贯穿", vocal="纯音乐")
        sys_p, _usr_p = ss.build_generate_prompts(
            "安静的森林", "欧洲", "平静", "古典柔板", "中文", "纯音乐", arr, music_style="欧洲古典", layering="平稳贯穿")
        self.assertIn("Instrumental, no vocals", sys_p)
        self.assertIn("square-bracketed English instrumental section cues", sys_p)

    def test_llm_routing_all_four_providers(self):
        seen = []

        class FakeApi:
            def __init__(self, model):
                self.model = model
                self.last_error = ""

            def generate_text(self, s, u):
                seen.append((self.model, s, u))
                return "ok"

        for prov in ("gemini", "deepseek", "strata"):
            out = ss.call_suno_llm(prov, "sys", "usr", llm_factory=FakeApi)
            self.assertEqual(out, "ok")
        self.assertEqual(len(seen), 3)

        grok_seen = []
        out_g = ss.call_suno_llm("grok", "sys", "usr", grok_fn=lambda p: (grok_seen.append(p) or "grok_ok"))
        self.assertEqual(out_g, "grok_ok")
        self.assertEqual(len(grok_seen), 1)
        self.assertIn("sys", grok_seen[0])
        self.assertIn("usr", grok_seen[0])

    def test_persistence_survives_list_normalize_and_topic_sync_without_touching_project_config(self):
        import importlib.util
        import project_manager
        if not hasattr(project_manager, "sync_channel_list_item_from_full_config"):
            spec = importlib.util.spec_from_file_location("_real_pm_t518", os.path.join(ROOT, "project_manager.py"))
            project_manager = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(project_manager)
        from gui.dl.list_store import _normalize_channel_list_item_for_storage

        orig_pc = project_manager.PROJECT_CONFIG
        sentinel = {"pid": "do-not-touch"}
        project_manager.PROJECT_CONFIG = sentinel
        try:
            row = {"id": "story-1", "story_id": "story-1", "title": "诗篇23", "summary": "从幽谷到青草地"}
            st = ss.load_story_suno(row)
            st["title"] = "幽谷生花"
            st["style"] = "Mandarin duet gufeng pop."
            st["lyrics"] = "[Verse 1]\n寒灯孤影"
            ss.save_story_suno(row, st)

            # Must not touch global PROJECT_CONFIG
            self.assertEqual(project_manager.PROJECT_CONFIG, {"pid": "do-not-touch"})

            # Survives list normalization
            _normalize_channel_list_item_for_storage(row, "")
            self.assertEqual(row["suno_music"]["title"], "幽谷生花")

            # Survives project sync onto same story row
            project_manager.sync_channel_list_item_from_full_config(row, {"pid": "p1", "story_id": "story-1", "video_title": "成片"})
            self.assertEqual(row["suno_music"]["title"], "幽谷生花")
            self.assertEqual(row["suno_music"]["lyrics"], "[Verse 1]\n寒灯孤影")

            # Survives JSON roundtrip
            reloaded = json.loads(json.dumps(row, ensure_ascii=False))
            loaded = ss.load_story_suno(reloaded)
            self.assertEqual(loaded["title"], "幽谷生花")
            self.assertEqual(loaded["lyrics"], "[Verse 1]\n寒灯孤影")
        finally:
            project_manager.PROJECT_CONFIG = orig_pc


class StorySunoManualTest(unittest.TestCase):
    def setUp(self):
        import config
        from utility import llm_api

        self.llm_api = llm_api
        self.prefs = {}
        self.dialogs = []
        self.replies = []

        def save(values):
            self.prefs.update(values)

        def show(api, system_prompt, user_prompt=None, **kwargs):
            self.dialogs.append({
                "model": api.model,
                "system": system_prompt,
                "user": user_prompt,
                "thread": threading.current_thread(),
            })
            reply = self.replies.pop(0)
            api._last_dialog_cancelled = reply is None
            return llm_api.MANUAL, reply

        patches = [
            mock.patch.object(config, "load_yt_tools_prefs", side_effect=lambda: dict(self.prefs)),
            mock.patch.object(config, "save_yt_tools_prefs", side_effect=save),
            mock.patch.object(llm_api.LLMApi, "_show_model_dialog", autospec=True, side_effect=show),
            mock.patch.object(llm_api.LLMApi, "_chat_completions", side_effect=AssertionError("real LLM call")),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def queue(self, obj):
        fence = chr(96) * 3
        self.replies.append("以下是结果：\n" + fence + "json\n" + json.dumps(obj, ensure_ascii=False) + "\n" + fence)

    def test_manual_is_first_and_defaults_preserve_remembered_choices(self):
        self.assertEqual(ss.LLM_OPTIONS[0], (self.llm_api.MANUAL, "手动窗口（免费）"))
        self.assertEqual(ss.LLM_OPTIONS[1:], (
            ("gemini", "Gemini (API)"), ("grok", "Grok (网页)"),
            ("deepseek", "DeepSeek"), ("strata", "Strata (本机)"),
        ))
        self.assertEqual(ss.load_preferred_llm(), self.llm_api.MODEL_MANUAL)
        self.assertEqual(ss.load_story_llm({}), "manual")
        self.assertEqual(ss.load_story_llm({"suno_music": {"title": "old"}}), "manual")
        self.assertEqual(self.prefs, {})  # reading defaults writes nothing
        for bad in ("", None, "unknown"):
            self.prefs[ss.SUNO_LLM_PREF_KEY] = bad
            self.assertEqual(ss.load_story_llm({}), "manual")
        for key in ("gemini", "grok", "deepseek", "strata", "manual"):
            self.prefs[ss.SUNO_LLM_PREF_KEY] = key
            self.prefs[ss.SUNO_LLM_MIGRATION_PREF_KEY] = ss.SUNO_LLM_MIGRATION_VERSION
            self.assertEqual(ss.load_preferred_llm(), key)
            self.assertEqual(ss.load_story_llm({}), key)
            row = {"suno_music": {"llm": key, "llm_migration": ss.SUNO_LLM_MIGRATION_VERSION}}
            self.prefs[ss.SUNO_LLM_PREF_KEY] = "grok" if key != "grok" else "deepseek"
            self.assertEqual(ss.load_story_llm(row), key)
            ss.save_story_suno(row, ss.load_story_suno(row))
            self.assertEqual(row["suno_music"]["llm"], key)
        self.assertEqual(ss.save_preferred_llm("手动窗口（免费）"), "manual")
        self.assertEqual(self.prefs[ss.SUNO_LLM_PREF_KEY], "manual")

    def test_all_three_actions_use_existing_manual_window(self):
        self.queue({"region": "中国", "style": "江南", "emotion": "平静", "vocal": "女声"})
        rec = ss.recommend_suno_options("manual", "江南小桥流水")
        self.assertEqual((rec["region"], rec["music_style"]), ("大陆", "江南"))

        self.queue({"title": "小桥", "style": "Warm Jiangnan folk " + "music " * 10,
                    "lyrics": "[Verse 1]\n小桥流水\n月色温柔"})
        arr = ss.compute_auto_arrangement_v2("江南", "平静", rec["rhythm"], rec["layering"])
        gen = ss.generate_suno_pair("manual", "江南小桥流水", "中国", "平静", rec["rhythm"],
                                    "中文", "女声", arr, music_style="江南")
        self.assertEqual(gen["title"], "小桥")
        self.assertEqual(gen["lyrics"], "[Verse 1]\n小桥流水\n月色温柔")

        self.queue({"lyrics": "[Verse 1]\n新的歌词\n第二行"})
        lyr = ss.rewrite_suno_lyrics("manual", "江南", gen["style"], gen["lyrics"], "中文", "女声")
        self.assertEqual(lyr, "[Verse 1]\n新的歌词\n第二行")

        # An overlong style opens the same manual window once more.
        self.queue({"title": "长", "style": "A" * 1050, "lyrics": "[Verse]\n歌词"})
        self.replies.append('{"style": "Shorter Jiangnan folk"}')
        gen2 = ss.generate_suno_pair("manual", "江南", "中国", "平静", rec["rhythm"],
                                     "中文", "女声", arr, music_style="江南")
        self.assertEqual(gen2["style"], "Shorter Jiangnan folk")
        self.assertEqual(len(self.dialogs), 5)
        self.assertTrue(all(d["model"] == self.llm_api.MANUAL for d in self.dialogs))

    def test_manual_pasted_json_is_tolerant(self):
        cases = [
            '推荐如下：{见下} {"region": "欧洲", "style": "西班牙", "emotion": "欢快",} 希望喜欢 {结束}',
            '{“region”： “x”}',
            '{“region”: “欧洲”, “style”: “西班牙”, “emotion”: “欢快”}',
            "<think>draft {not json}</think>\ufeff{'region': '欧洲', 'style': '西班牙', 'emotion': '欢快'}",
            '{"region": "欧洲", "style": "西班牙",\t"emotion": "欢快", "reason": "第一行\n第二行"}',
            '{"region": "欧洲", "style": "西班牙", "emotion": "欢快", "main_instruments": ["吉他", "响板"]}',
        ]
        valid = [cases[0]] + cases[2:]
        for raw in valid:
            with self.subTest(raw=raw):
                self.replies.append(raw)
                rec = ss.recommend_suno_options("manual", "故事")
                self.assertEqual(rec["music_style"], "西班牙")
                if "main_instruments" in raw:
                    self.assertTrue(rec["main_instruments"].startswith("木吉他、响板"))
        self.replies.append("没有 JSON")
        with self.assertRaises(ValueError):
            ss.recommend_suno_options("manual", "故事")
        self.replies.append("{}")
        with self.assertRaises(ValueError):
            ss.recommend_suno_options("manual", "故事")

        self.replies.append('[Verse 1]\n直接贴回的歌词'.replace('\\n','\n'))
        self.assertEqual(
            ss.rewrite_suno_lyrics("manual", "故事", "folk", "", "中文", "女声"),
            "[Verse 1]\n直接贴回的歌词",
        )

    def test_manual_cancel_raises_cancelled(self):
        self.replies.append(None)
        with self.assertRaises(ss.ManualCancelled):
            ss.recommend_suno_options("manual", "故事")
        self.replies.append("")
        with self.assertRaises(RuntimeError):
            ss.rewrite_suno_lyrics("manual", "故事", "folk", "", "中文", "女声")




class StorySunoT525Test(unittest.TestCase):
    def test_new_chinese_styles_and_instrument_table(self):
        for st in ("古风", "中国风", "戏腔·黄梅戏", "戏腔·京剧"):
            self.assertIn(st, ss.styles_of_area("中国"))
        self.assertEqual(len(ss.STYLE_OPTIONS), 81)
        self.assertEqual(ss.DEFAULT_STYLE, "中国传统")
        self.assertTrue(120 <= len(ss.INSTRUMENT_TABLE) <= 180)
        self.assertEqual(len(ss.INSTRUMENT_TABLE), len(ss.INSTRUMENT_BY_ZH))
        for zh, en, role, tags in ss.INSTRUMENT_TABLE:
            self.assertTrue(zh and en and tags, zh)
            self.assertIn(role, ("primary", "secondary", "both"))
        jing = ss.style_instruments("戏腔·京剧")[0]
        for name in ("京胡", "板鼓", "二胡"):
            self.assertIn(name, jing)
        groups = dict(ss.instrument_choices("港风", "primary"))
        self.assertNotIn("二胡", groups.get("适合当前风格", []))
        self.assertNotIn("古筝", groups.get("适合当前风格", []))
        self.assertIn("二胡", groups.get("其他", []))
        self.assertIn("古筝", groups.get("其他", []))
        self.assertIn("电钢琴", groups.get("适合当前风格", []))
        order = [g for g, _ in ss.instrument_choices("江南", "secondary")]
        self.assertEqual(order[:2], ["适合当前风格", "通用"])

    def test_recommend_uses_condensed_scenes_and_validates_instruments(self):
        scenes = [{"caption": f"场{i}", "visual": "画面" * 80, "speak_action": "说话", "mood": "平静", "location": "江南"} for i in range(40)]
        text = ss.condense_scene_json({"scene_content": scenes})
        self.assertTrue(text)
        self.assertLessEqual(len(text), ss.SCENE_CONTEXT_MAX_CHARS)
        self.assertIn("讲话", text)
        _sys, usr = ss.build_recommend_prompts("摘要", scene_context=text)
        self.assertIn("场景内容", usr)
        self.assertIn("摘要", usr)
        rec = ss.parse_recommend_response(json.dumps({
            "region": "中国", "style": "港风", "emotion": "怀念",
            "main_instruments": "萨克斯、不存在的乐器、电钢琴",
            "aux": ["弦乐组", "火星鼓"],
            "front_detail": "稀疏开场", "back_detail": "逐层加入",
        }, ensure_ascii=False))
        self.assertEqual(rec["main_instruments"], "萨克斯、电钢琴")
        self.assertEqual(rec["aux"], "弦乐组")
        self.assertEqual((rec["front_detail"], rec["back_detail"]), ("稀疏开场", "逐层加入"))

    def test_detail_rhythm_defaults_and_migration(self):
        for rhy in ss.RHYTHM_OPTIONS_V2:
            for lay in ss.LAYERING_OPTIONS:
                for seg in ("front", "back"):
                    label = ss.auto_detail_rhythm(rhy, lay, seg)
                    self.assertIn(label, ss.DETAIL_RHYTHM_CATALOG, (rhy, lay, seg))
        self.assertEqual(ss.auto_detail_rhythm("流行抒情", "逐层递进", "front"), "稀疏开场")
        self.assertEqual(ss.auto_detail_rhythm("流行抒情", "渐弱收尾", "back"), "舒缓回落")
        arr = ss.compute_auto_arrangement_v2("江南", "平静", "丝竹行板", "逐层递进")
        self.assertEqual(arr["front_rhythm"], "稀疏开场")
        self.assertIn("琵琶", arr["back_instruments"])

        row = {"suno_music": {
            "schema": 2, "region": "中国", "music_style": "港风",
            "emotion": "怀念", "rhythm": "流行抒情", "layering": "逐层递进",
            "main_instruments": "电钢琴、神秘古乐器", "aux": "弦乐组",
            "arrangement": {
                "front_rhythm": "driving string ostinato; sparse opening",
                "back_rhythm": "完全自创的节奏描述",
            },
            "manual_fields": ["main_instruments", "front_rhythm", "back_rhythm"],
        }}
        loaded = ss.load_story_suno(row)
        self.assertEqual(loaded["main_instruments"], "电钢琴、神秘古乐器")
        self.assertIn(loaded["arrangement"]["front_rhythm"], ss.DETAIL_RHYTHM_CATALOG)
        self.assertTrue(loaded["arrangement"]["back_rhythm"].startswith(ss.DETAIL_CUSTOM_PREFIX))
        self.assertIn("完全自创的节奏描述", loaded["arrangement"]["back_rhythm"])
        ss.save_story_suno(row, loaded)
        again = ss.load_story_suno(json.loads(json.dumps(row, ensure_ascii=False)))
        self.assertEqual(again["main_instruments"], "电钢琴、神秘古乐器")
        self.assertEqual(again["arrangement"]["back_rhythm"], loaded["arrangement"]["back_rhythm"])

    def test_suno_limits_match_verified_caps(self):
        self.assertEqual(ss.STYLE_HARD_MAX, 1000)
        self.assertEqual(ss.LYRICS_HARD_MAX, 5000)
        self.assertEqual((ss.STYLE_TARGET_MIN, ss.STYLE_TARGET_MAX), (250, 450))
        sys_p, _ = ss.build_generate_prompts(
            "故事", "中国", "平静", "流行抒情", "中文", "女声",
            ss.compute_auto_arrangement_v2("港风", "平静", "流行抒情", "平稳贯穿"),
            music_style="港风",
        )
        self.assertIn("vintage electric piano", sys_p)


class StorySunoT526Test(unittest.TestCase):
    def test_segment_defaults_and_english_prompt(self):
        args = ("电影史诗", "平静", ss.style_rhythms("电影史诗")[0])
        main = "小提琴、大提琴、钢琴、长笛"
        steady = ss.compute_auto_arrangement_v2(*args, "平稳贯穿", main, "弦乐组、打击乐")
        self.assertEqual(steady["front_instruments"], main)
        self.assertEqual(steady["front_aux"], "弦乐组、打击乐")
        self.assertEqual(steady["back_instruments"], main)
        self.assertEqual(steady["back_aux"], "弦乐组、打击乐")
        sparse = ss.compute_auto_arrangement_v2(*args, "先抑后扬", main, "弦乐组、打击乐")
        self.assertEqual(sparse["front_instruments"], "小提琴、大提琴")
        self.assertEqual(sparse["front_aux"], "")
        self.assertEqual(sparse["back_aux"], "弦乐组、打击乐")
        ending = ss.compute_auto_arrangement_v2(*args, "渐弱收尾", main, "打击乐")
        self.assertEqual(ending["back_aux"], "")
        summary = ss.format_arrangement_summary(steady)
        self.assertIn("小提琴", summary)
        self.assertNotIn("violin", summary)
        _, user = ss.build_generate_prompts("故事", "电影/现代", "平静", args[2], "中文", "女声", steady,
                                             music_style="电影史诗", layering="平稳贯穿")
        self.assertIn("主要乐器=violin, cello, piano, flute；烘托乐器=string section, percussion", user)

    def test_legacy_segment_migration_preserves_custom_and_split_edits(self):
        row = {"suno_music": {
            "schema": 2, "region": "电影/现代", "music_style": "电影史诗",
            "main_instruments": "小提琴、大提琴", "aux": "弦乐组",
            "arrangement": {
                "front_instruments": "violin, cello, my custom instrument",
                "back_instruments": "warm violin, cello, string section, percussion, warm strings",
            },
            "manual_fields": ["front_instruments", "back_instruments"],
        }}
        loaded = ss.load_story_suno(row)
        a = loaded["arrangement"]
        self.assertEqual(a["front_instruments"], "小提琴、大提琴、my custom instrument")
        self.assertEqual(a["front_aux"], "")
        self.assertEqual(a["back_instruments"], "小提琴、大提琴")
        self.assertEqual(a["back_aux"], "弦乐组、打击乐")
        self.assertNotIn("front_aux", row["suno_music"]["arrangement"])
        # The two pickers remain independent after saving.
        a["back_aux"] = ""
        loaded["manual_fields"] = ["front_instruments", "front_aux", "back_aux"]
        ss.save_story_suno(row, loaded)
        again = ss.load_story_suno(json.loads(json.dumps(row)))
        self.assertEqual(again["arrangement"]["back_aux"], "")
        self.assertEqual(again["arrangement"]["front_instruments"], a["front_instruments"])
        self.assertNotIn("back_instruments", again["manual_fields"])

    def test_model_migration_runs_once(self):
        import config
        prefs = {"story_suno_llm": "gemini", "channel": "keep"}
        with mock.patch.object(config, "load_yt_tools_prefs", side_effect=lambda: dict(prefs)), \
             mock.patch.object(config, "save_yt_tools_prefs", side_effect=lambda v: prefs.update(v)):
            self.assertEqual(ss.load_preferred_llm(), "manual")
            self.assertEqual(ss.migrate_preferred_llm(), "manual")
            self.assertEqual(prefs, {
                "story_suno_llm": "manual", "channel": "keep",
                "story_suno_llm_migration": ss.SUNO_LLM_MIGRATION_VERSION,
            })
            # An unsaved old story still presents manual, without rewriting on read.
            old = {"llm": "gemini", "suno_music": {"llm": "gemini"}, "setting": "gemini"}
            ss.save_preferred_llm("gemini")
            self.assertEqual(ss.migrate_preferred_llm(), "gemini")
            self.assertEqual(ss.load_preferred_llm(), "gemini")
            self.assertEqual(ss.load_story_llm({}), "gemini")
            self.assertEqual(ss.load_story_llm(old), "manual")
            self.assertEqual(old["suno_music"], {"llm": "gemini"})
            ss.save_story_suno(old, ss.load_story_suno(old))
            self.assertEqual(old["suno_music"]["llm"], "manual")
            self.assertEqual(old["llm"], "gemini")
            self.assertEqual(old["suno_music"]["llm_migration"], ss.SUNO_LLM_MIGRATION_VERSION)
            chosen = ss.load_story_suno(old)
            chosen["llm"] = "gemini"
            ss.save_story_suno(old, chosen)
            self.assertEqual(ss.load_story_llm(old), "gemini")
            other = {"suno_music": {"llm": "strata"}}
            self.assertEqual(ss.load_story_llm(other), "strata")
            ss.save_story_suno(other, ss.load_story_suno(other))
            self.assertEqual(other["suno_music"]["llm"], "strata")


class StorySunoT527Test(unittest.TestCase):
    def test_attach_suno_clips_to_story_and_preserve_on_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            dl_dir = os.path.join(tmp, "downloads")
            chan_dir = os.path.join(tmp, "channel")
            os.makedirs(dl_dir, exist_ok=True)
            mp3_1 = os.path.join(dl_dir, "raw1.mp3")
            mp3_2 = os.path.join(dl_dir, "raw2.mp3")
            with open(mp3_1, "wb") as f:
                f.write(b"ID3" + b"\x00" * 16000)
            with open(mp3_2, "wb") as f:
                f.write(b"ID3" + b"\x01" * 16000)

            story = {"id": "st1", "story_id": "st1", "title": "幽谷生花"}
            clips = [
                {"id": "11111111-1111-1111-1111-111111111111", "title": "幽谷生花", "duration": "3:40", "path": mp3_1},
                {"id": "22222222-2222-2222-2222-222222222222", "title": "幽谷生花", "duration": "3:52", "path": mp3_2},
            ]
            attached = ss.attach_suno_clips_to_story(story, clips, title="幽谷生花", channel_path=chan_dir)
            self.assertEqual(len(attached), 2)
            self.assertTrue(attached[0]["path"].endswith("幽谷生花_1.mp3"))
            self.assertTrue(attached[1]["path"].endswith("幽谷生花_2.mp3"))
            self.assertTrue(os.path.isfile(attached[0]["path"]))
            self.assertTrue(os.path.isfile(attached[1]["path"]))
            self.assertEqual(attached[0]["url"], "https://suno.com/song/11111111-1111-1111-1111-111111111111")
            # Empty story 'media' is populated with clip 1
            self.assertEqual(story["media"], attached[0]["path"])
            self.assertEqual(ss.suno_audio_files_of(story), [attached[0]["path"], attached[1]["path"]])

            # Saving dialog state preserves clips and audio_files
            st = ss.load_story_suno(story)
            st["title"] = "幽谷生花"
            ss.save_story_suno(story, st)
            self.assertEqual(len(story["suno_music"]["clips"]), 2)
            self.assertEqual(len(story["suno_music"]["audio_files"]), 2)

            # Detaching one audio file removes it from metadata but keeps file on disk
            ss.remove_suno_audio_file(story, attached[1]["path"])
            self.assertEqual(ss.suno_audio_files_of(story), [attached[0]["path"]])
            self.assertTrue(os.path.isfile(attached[1]["path"]))

            # Existing story 'media' is never clobbered
            existing_media = os.path.join(tmp, "existing.mp4")
            with open(existing_media, "wb") as f:
                f.write(b"MP4")
            story2 = {"id": "st2", "title": "已有视频", "media": existing_media}
            attached2 = ss.attach_suno_clips_to_story(story2, clips[:1], title="已有视频", channel_path=chan_dir)
            self.assertEqual(story2["media"], existing_media)
            self.assertEqual(ss.suno_audio_files_of(story2), [attached2[0]["path"]])

    def test_suno_cdp_generate_song_dry_run_and_live_mock(self):
        from utility import story_suno_cdp as suno_cdp

        events = []

        class FakeLoc:
            def __init__(self, sel, store):
                self.sel = sel
                self.store = store
                self.first = self

            def count(self):
                return 1 if self.sel in (suno_cdp.LYRICS_SELECTORS[0], suno_cdp.STYLES_SELECTORS[0]) else 0

            def is_visible(self):
                return self.count() > 0

            def evaluate(self, _js):
                return "DIV" if "Lyrics" in self.sel else "TEXTAREA"

            def scroll_into_view_if_needed(self, timeout=3000):
                pass

            def click(self, timeout=3000):
                self.store["focused"] = self.sel

            def inner_text(self):
                return self.store.get("lyrics", "")

            def fill(self, val):
                self.store["lyrics"] = val

        class FakeKeyboard:
            def __init__(self, store):
                self.store = store

            def press(self, key):
                if key == "Backspace":
                    self.store["lyrics"] = ""

            def insert_text(self, text):
                self.store["lyrics"] = text

        class FakePage:
            def __init__(self):
                self.store = {"lyrics": "", "styles": "", "title": ""}
                self.keyboard = FakeKeyboard(self.store)

            def locator(self, sel):
                return FakeLoc(sel, self.store)

            def get_by_role(self, *_a, **_kw):
                return FakeLoc("none", self.store)

            def evaluate(self, js, arg=None):
                if js == suno_cdp.PAGE_STATE_JS:
                    return {"hasTabs": True, "loginHint": False, "creditError": ""}
                if js == suno_cdp.TAB_STATE_JS:
                    return {"found": True, "selected": True}
                if js == suno_cdp.SET_PROMPT_JS:
                    self.store["styles"] = arg["text"]
                    return len(arg["text"])
                if js == suno_cdp.SET_INPUT_JS:
                    self.store["title"] = arg["text"]
                    return len(arg["text"])
                return None

        fake = FakePage()
        with mock.patch.object(suno_cdp, "_first_visible", return_value=suno_cdp.STYLES_SELECTORS[0]), \
             mock.patch.object(suno_cdp, "click_create", side_effect=AssertionError("dry_run must not click Create")):
            res = suno_cdp.generate_song_on_page(
                fake, style="warm acoustic folk", lyrics="[Verse 1]\n你好", title="晨光",
                instrumental=False, dry_run=True, clear_after_dry_run=True, sleep=lambda _x: None,
            )
            self.assertTrue(res["dry_run"])
            self.assertEqual(res["filled"]["style_len"], len("warm acoustic folk"))
            self.assertEqual(res["filled"]["lyrics_len"], len("[Verse 1]\n你好"))
            self.assertEqual(res["filled"]["title"], "晨光")
            # Cleared after dry run
            self.assertEqual(fake.store["lyrics"], "")
            self.assertEqual(fake.store["styles"], "")
            self.assertEqual(fake.store["title"], "")

        # Full mocked generation (with Create + wait + download)
        fake2 = FakePage()
        fake_clips = [
            {"id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "title": "晨光", "duration": "3:10", "status": "complete"},
            {"id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "title": "晨光", "duration": "3:22", "status": "complete"},
        ]
        with mock.patch.object(suno_cdp, "_first_visible", return_value=suno_cdp.STYLES_SELECTORS[0]), \
             mock.patch.object(suno_cdp, "wait_list_loaded", return_value=[]), \
             mock.patch.object(suno_cdp, "click_create", side_effect=lambda *_a: events.append("create")), \
             mock.patch.object(suno_cdp, "wait_new_clips", return_value=fake_clips), \
             mock.patch.object(suno_cdp, "download_story_clips", return_value=[
                      dict(fake_clips[0], path="/tmp/a.mp3"), dict(fake_clips[1], path="/tmp/b.mp3")]):
            res2 = suno_cdp.generate_song_on_page(
                fake2, style="warm acoustic folk", lyrics="", title="晨光",
                instrumental=True, dry_run=False, sleep=lambda _x: None,
            )
            self.assertEqual(events, ["create"])
            self.assertEqual(len(res2["clips"]), 2)
            self.assertEqual(res2["clips"][0]["url"], "https://suno.com/song/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
            self.assertEqual(fake2.store["lyrics"], "")  # instrumental leaves lyrics empty


class StorySunoIntegrationAndSourceTest(unittest.TestCase):
    def test_old_button_removed_and_new_button_placed_cleanly(self):
        with open(os.path.join(ROOT, "gui", "workflow", "wf_layout.py"), "rb") as _f:
            wf_raw = _f.read()
        self.assertTrue(wf_raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", wf_raw)
        wf_txt = wf_raw.decode("utf-8-sig")
        self.assertNotIn('text="SUNO"', wf_txt)
        self.assertIn('text="音效"', wf_txt)

        with open(os.path.join(ROOT, "gui", "dl", "scene_editor.py"), "rb") as _f:
            se_raw = _f.read()
        self.assertFalse(se_raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", se_raw)
        se_txt = se_raw.decode("utf-8")
        self.assertIn('scene_ui["suno_story_btn"]', se_txt)
        self.assertIn('open_story_suno_dialog', se_txt)

        with open(os.path.join(ROOT, "gui", "dl", "channel_videos_dialog.py"), "rb") as _f:
            cv_raw = _f.read()
        self.assertFalse(cv_raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", cv_raw)
        cv_txt = cv_raw.decode("utf-8")
        self.assertIn("before_story_switch_suno", cv_txt)

        # Old module kept intact
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "gui", "suno_music_prompt_gui.py")))

    def test_suno_button_sits_next_to_program_button(self):
        import ast
        import textwrap
        import types
        import tkinter as tk
        from tkinter import ttk

        with open(os.path.join(ROOT, "gui", "dl", "scene_editor.py"), "r", encoding="utf-8") as f:
            source = f.read()
        tree = ast.parse(source)
        create = None
        register = None
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if not isinstance(body, list):
                continue
            for i, stmt in enumerate(body):
                if isinstance(stmt, ast.If) and any(
                    isinstance(c, ast.FunctionDef) and c.name == "_open_story_suno" for c in stmt.body
                ):
                    create = stmt
                    for j in range(i, len(body)):
                        seg = ast.get_source_segment(source, body[j]) or ""
                        if seg == 'scene_ui["gen_row"].add(program_btn, "program", padx=gen_row_mod.BUTTON_PADX)':
                            register = body[j:j + 4]
                            break
        self.assertIsNotNone(create)
        self.assertIsNotNone(register)
        self.assertEqual(ast.unparse(create.test), "callable(on_save_story)")

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk unavailable: {exc}")
        root.withdraw()
        try:
            from gui.dl import gen_row as gr
            import gui.story_suno_dialog as dialog

            for enabled in (True, False):
                host = ttk.Frame(root)
                old_row = ttk.Frame(root)
                row = gr.GenRow(host)
                combo = ttk.Combobox(host)
                row.add(combo, "combo")
                style = gr.configure_button_style()
                buttons = {name: ttk.Button(host, text=name, style=style)
                           for name in ("program_btn", "cast_btn", "smart_btn")}
                ui = {"prompt_combo": combo, "gen_row": row}
                detail = {"title": "story"}
                env = dict(buttons, ttk=ttk, scene_ui=ui, gen_row_mod=gr, smart_style=style,
                           on_save_story=(lambda: None) if enabled else None,
                           dlg=root, video_detail=detail, persist=lambda *a, **k: True,
                           _story_analysis_text=lambda *a: "draft")
                module = ast.Module(body=[create] + register, type_ignores=[])
                exec(compile(ast.fix_missing_locations(module), "scene_editor_buttons", "exec"), env)
                keys = [key for _w, key, _kw in row.items]
                if not enabled:
                    self.assertEqual(keys, ["combo", "program", "cast", "smart"])
                    continue
                self.assertEqual(keys, ["combo", "program", "suno", "cast", "smart"])
                btn = ui["suno_story_btn"]
                self.assertIs(btn.master, host)
                self.assertEqual(old_row.winfo_children(), [])
                self.assertEqual(str(btn.cget("style")), style)
                self.assertEqual(btn.cget("text"), "SUNO")
                row.show("step", False)
                row.relayout()
                self.assertEqual(
                    [w for w in host.pack_slaves()],
                    [combo, buttons["program_btn"], btn, buttons["cast_btn"], buttons["smart_btn"]],
                )
                with mock.patch.object(dialog, "open_story_suno_dialog") as opened:
                    btn.invoke()
                    opened.assert_called_once()
                    self.assertIs(opened.call_args.args[0], root)
                    self.assertIs(opened.call_args.args[1], detail)
        finally:
            _close_tk_root(root)

    def test_withdrawn_tk_smoke_no_auto_recommend_and_safe_switch(self):
        # Earlier Tk tests in the same process can leave Tcl in a state where this
        # window aborts the interpreter (Tcl_AsyncDelete), so run it in a fresh process.
        import os
        import subprocess
        import sys

        if os.environ.get("AICOMPOSER_SUNO_TK_SMOKE_CHILD") != "1":
            env = dict(os.environ, AICOMPOSER_SUNO_TK_SMOKE_CHILD="1", PYTHONIOENCODING="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "-v",
                 "tests.test_t518u_story_suno.StorySunoIntegrationAndSourceTest."
                 "test_withdrawn_tk_smoke_no_auto_recommend_and_safe_switch"],
                cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=120,
            )
            out = (proc.stdout or "") + (proc.stderr or "")
            if "skipped" in out:
                self.skipTest("Tk unavailable in child process")
            self.assertEqual(proc.returncode, 0, out)
            self.assertIn("Ran 1 test", out)
            return
        import tkinter as tk
        from gui.story_suno_dialog import open_story_suno_dialog

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk unavailable: {exc}")
        root.withdraw()
        root._summary_drop_ctx = {}
        persisted = []
        llm_calls = []

        def fake_caller(provider, sys_p, usr_p):
            llm_calls.append((provider, sys_p))
            if "music director" in sys_p:
                return json.dumps({"region": "西洋古典", "emotion": "平静", "rhythm": "宏大→平静", "vocal": "纯音乐", "reason": "庄严舒缓"}, ensure_ascii=False)
            return json.dumps({"title": "静谷", "style": "Western classical orchestra, Instrumental, no vocals. " + ("x" * 380), "lyrics": "[Intro - Strings]\n\n[Outro - Piano]"}, ensure_ascii=False)

        try:
            import config as _config
            isolated_prefs = {}
            for _name, _impl in (
                ("load_yt_tools_prefs", lambda: dict(isolated_prefs)),
                ("save_yt_tools_prefs", lambda values: isolated_prefs.update(values)),
            ):
                _patcher = mock.patch.object(_config, _name, side_effect=_impl)
                _patcher.start()
                self.addCleanup(_patcher.stop)
            story1 = {"id": "s1", "story_id": "s1", "title": "测试故事1", "summary": "从喧嚣归于安静"}
            with mock.patch.object(ss, "save_preferred_llm", return_value="gemini"):
                win = open_story_suno_dialog(
                    root, story1,
                    persist_fn=lambda vd: (persisted.append(vd.get("suno_music")) or True),
                    caller=fake_caller,
                )
                win.withdraw()
                root.update()

                # Never auto-recommends on open
                self.assertEqual(len(llm_calls), 0)

                ctl = win._suno_ctl
                # Manual fine-tune edit is preserved when region changes
                ctl["vars"]["arr"]["front_instruments"].set("竖琴、大提琴")
                ctl["vars"]["music_style"].set("日本传统/古风")
                ctl["recompute"]()
                self.assertEqual(ctl["vars"]["arr"]["front_instruments"].get(), "竖琴、大提琴")
                ctl["restore_auto"]()
                self.assertNotEqual(ctl["vars"]["arr"]["front_instruments"].get(), "竖琴、大提琴")

                # t526u: each segment uses the same grouped multi-select popup.
                def descendants(widget):
                    for child in widget.winfo_children():
                        yield child
                        yield from descendants(child)

                from tkinter import ttk
                ctl["toggle_fine"]()
                win.geometry("740x580")
                root.update_idletasks()
                fine = ctl["widgets"]["fine_frame"]
                segment_buttons = ctl["widgets"]["segment_inst_btns"]
                self.assertEqual(set(segment_buttons), {
                    "front_instruments", "front_aux", "back_instruments", "back_aux"
                })
                self.assertLessEqual(fine.winfo_reqwidth(), 740 - 16)
                labels = [str(w.cget("text")) for w in descendants(win) if isinstance(w, (ttk.Label, tk.Label))]
                self.assertIn("烘托乐器:", labels)
                self.assertFalse(any("次要乐器" in x for x in labels))
                self.assertNotIn("乐器:", labels)

                arr_v = ctl["vars"]["arr"]
                ctl["vars"]["main_instruments"].set("钢琴、小提琴")
                # Open the front supporting picker and select one instrument.
                segment_buttons["front_aux"].invoke()
                popups = [w for w in win.winfo_children() if isinstance(w, tk.Toplevel)]
                self.assertEqual(len(popups), 1)
                popup = popups[0]
                popup.withdraw()
                self.assertTrue(popup.title().startswith("前段 · 烘托乐器"))
                actual_groups = [
                    str(w.cget("text")) for w in descendants(popup)
                    if isinstance(w, ttk.Label) and str(w.cget("text")) in ("适合当前风格", "通用", "其他")
                ]
                self.assertEqual(actual_groups, [g for g, _ in ss.instrument_choices(ctl["vars"]["music_style"].get(), "secondary")])
                boxes = {str(w.cget("text")): w for w in descendants(popup) if isinstance(w, ttk.Checkbutton)}
                for box in boxes.values():
                    if box.instate(["selected"]):
                        box.invoke()
                boxes["电子节奏"].invoke()
                next(w for w in descendants(popup) if isinstance(w, ttk.Button) and w.cget("text") == "确定").invoke()
                self.assertEqual(arr_v["front_aux"].get(), "电子节奏")
                self.assertIn("front_aux", ctl["state"]["manual_fields"])
                ctl["save"](quiet=True)
                self.assertEqual(story1["suno_music"]["arrangement"]["front_aux"], "电子节奏")
                ctl["restore_auto"]()
                self.assertFalse(ctl["state"]["manual_fields"])
                arr_v["back_aux"].set("铜管组")
                self.assertIn("back_aux", ctl["state"]["manual_fields"])
                ctl["toggle_fine"]()

                # Click recommend -> background thread updates UI and switches instrumental label
                ctl["widgets"]["btn_recommend"].invoke()
                deadline = time.time() + 5.0
                while ctl["state"]["busy"] and time.time() < deadline:
                    root.update()
                    time.sleep(0.02)
                root.update()
                self.assertEqual(len(llm_calls), 1)
                self.assertEqual(ctl["vars"]["region"].get(), "欧洲")
                self.assertEqual(ctl["vars"]["music_style"].get(), "欧洲古典")
                self.assertEqual(ctl["vars"]["vocal"].get(), "纯音乐")
                self.assertIn("纯音乐", str(ctl["widgets"]["lyrics_box"].cget("text")))

                # Click generate -> fills title/style/lyrics and persists
                ctl["widgets"]["btn_generate"].invoke()
                deadline = time.time() + 5.0
                while ctl["state"]["busy"] and time.time() < deadline:
                    root.update()
                    time.sleep(0.02)
                root.update()
                self.assertEqual(ctl["vars"]["title"].get(), "静谷")
                self.assertIn("[Intro - Strings]\n\n[Outro - Piano]", ctl["widgets"]["lyrics"].get("1.0", "end-1c"))
                self.assertTrue(persisted)
                self.assertEqual(story1["suno_music"]["title"], "静谷")

                cb = ctl["widgets"]["region_cb"]
                self.assertEqual(tuple(cb.cget("values")), tuple(ss.AREA_OPTIONS))
                self.assertEqual(tuple(ctl["widgets"]["style_cb"].cget("values")), ss.styles_of_area("欧洲"))
                # Recommend discarded manual edits and filled instruments
                self.assertEqual(ctl["vars"]["main_instruments"].get(), ss.style_instruments("欧洲古典")[0])
                self.assertFalse(ctl["state"]["manual_fields"])
                cb.set("中南美")
                cb.event_generate("<<ComboboxSelected>>")
                root.update()
                self.assertEqual(ctl["vars"]["music_style"].get(), "拉丁/加勒比")
                self.assertEqual(tuple(ctl["widgets"]["style_cb"].cget("values")), ss.styles_of_area("中南美"))
                scb = ctl["widgets"]["style_cb"]
                scb.set("巴西")
                scb.event_generate("<<ComboboxSelected>>")
                root.update()
                self.assertEqual(ctl["vars"]["main_instruments"].get(), ss.style_instruments("巴西")[0])
                self.assertIn(ctl["vars"]["rhythm"].get(), ss.style_rhythms("巴西"))
                ctl["vars"]["main_instruments"].set("木吉他")
                self.assertIn("main_instruments", ctl["state"]["manual_fields"])
                ctl["save"](quiet=True)
                self.assertEqual(story1["suno_music"]["region"], "中南美")
                self.assertEqual(story1["suno_music"]["music_style"], "巴西")
                self.assertEqual(story1["suno_music"]["main_instruments"], "木吉他")

                # t529u: classic defaults to 自动/无; picking classic does NOT change instruments
                ccb = ctl["widgets"]["classic_cb"]
                self.assertEqual(ctl["vars"]["classic"].get(), ss.CLASSIC_NONE)
                before_inst = ctl["vars"]["main_instruments"].get()
                ccb.set("里约 Bossa Nova · 耳语慵懒海风")
                ccb.event_generate("<<ComboboxSelected>>")
                root.update()
                self.assertEqual(ctl["vars"]["main_instruments"].get(), before_inst)

                # t529u: selecting 引导反思·对唱 auto-sets vocal to 男女对唱 when vocal not manually set
                lcb = ctl["widgets"]["layering_cb"]
                self.assertEqual(list(lcb.cget("values")), [ss.layering_display(x) for x in ss.layering_choices_for_style(ctl["vars"]["music_style"].get())])
                self.assertEqual(ctl["vars"]["layering"].get(), ss.layering_display(ctl["vars"]["layering"].get()))
                lcb.set("引导反思·对唱")
                lcb.event_generate("<<ComboboxSelected>>")
                root.update()
                self.assertEqual(ctl["vars"]["vocal"].get(), "男女对唱")

                # t529u anchoring: manual region/style/classic stay fixed during 帮我推荐,
                # while non-anchored fields (like main_instruments) are re-picked!
                ctl["widgets"]["btn_recommend"].invoke()
                deadline = time.time() + 5.0
                while ctl["state"]["busy"] and time.time() < deadline:
                    root.update()
                    time.sleep(0.02)
                root.update()
                self.assertEqual(ctl["vars"]["region"].get(), "中南美")
                self.assertEqual(ctl["vars"]["music_style"].get(), "巴西")
                self.assertEqual(ctl["vars"]["classic"].get(), "里约 Bossa Nova · 耳语慵懒海风")
                self.assertNotIn("main_instruments", ctl["state"]["manual_fields"])
                self.assertIn("region", ctl["state"]["manual_fields"])
                self.assertIn("music_style", ctl["state"]["manual_fields"])
                self.assertIn("classic", ctl["state"]["manual_fields"])

                # Simulate story switch hook -> saves & closes cleanly
                hook = root._summary_drop_ctx.get("before_story_switch_suno")
                self.assertTrue(callable(hook))
                hook()
                root.update()
                self.assertTrue(ctl["state"]["closed"])
                self.assertFalse(win.winfo_exists())

                # t527u: btn_make_song exists, runs in background thread, attaches clips and calls callback
                # Check btn_make_song on the fresh dialog
                with tempfile.TemporaryDirectory() as song_tmp:
                    fake_mp3 = os.path.join(song_tmp, "song.mp3")
                    with open(fake_mp3, "wb") as _f:
                        _f.write(b"ID3" + b"\x00" * 16000)
                    attached_cb = []
                    song_calls = []

                    def fake_song_maker(**kw):
                        song_calls.append((kw, threading.current_thread() is threading.main_thread()))
                        if callable(kw.get("status")):
                            kw["status"]("模拟生成中…")
                        return {"dry_run": False, "clips": [{"id": "33333333-3333-3333-3333-333333333333", "title": kw.get("title", ""), "path": fake_mp3}]}

                    story_song = {"id": "s_song", "story_id": "s_song", "title": "测试歌曲", "summary": "小桥流水"}
                    win_song = open_story_suno_dialog(
                        root, story_song,
                        persist_fn=lambda vd: True,
                        channel_path=song_tmp,
                        on_audio_attached=lambda: attached_cb.append(True),
                        song_maker=fake_song_maker,
                    )
                    win_song.withdraw()
                    cs = win_song._suno_ctl
                    self.assertIn("btn_make_song", cs["widgets"])
                    cs["vars"]["title"].set("测试歌曲")
                    cs["widgets"]["style"].insert("1.0", "Warm Jiangnan acoustic folk, 80 BPM")
                    cs["widgets"]["lyrics"].insert("1.0", "[Verse 1]\n小桥流水")
                    cs["widgets"]["btn_make_song"].invoke()
                    end_s = time.time() + 5.0
                    while cs["state"]["busy"] and time.time() < end_s:
                        root.update()
                        time.sleep(0.02)
                    root.update()
                    self.assertEqual(len(song_calls), 1)
                    self.assertFalse(song_calls[0][1])  # ran in background thread
                    self.assertEqual(song_calls[0][0]["title"], "测试歌曲")
                    self.assertEqual(len(attached_cb), 1)
                    self.assertEqual(len(ss.suno_audio_files_of(story_song)), 1)
                    self.assertEqual(story_song["media"], ss.suno_audio_files_of(story_song)[0])
                    cs["save_and_close"](quiet=True)
                    root.update()

                # Manual window flow, still inside this isolated subprocess.
                import config
                from utility import llm_api

                manual_prefs = {}
                manual_dialogs = []
                manual_replies = []

                def fake_manual(api, system_prompt, user_prompt=None, **kwargs):
                    manual_dialogs.append((api.model, threading.current_thread() is threading.main_thread()))
                    reply = manual_replies.pop(0)
                    api._last_dialog_cancelled = reply is None
                    return llm_api.MANUAL, reply

                def save_manual_prefs(values):
                    manual_prefs.update(values)

                with mock.patch.object(config, "load_yt_tools_prefs", side_effect=lambda: dict(manual_prefs)), \
                     mock.patch.object(config, "save_yt_tools_prefs", side_effect=save_manual_prefs), \
                     mock.patch.object(ss, "save_preferred_llm", side_effect=lambda v: (save_manual_prefs({ss.SUNO_LLM_PREF_KEY: ss.normalize_llm_key(v)}) or ss.normalize_llm_key(v))), \
                     mock.patch.object(llm_api.LLMApi, "_show_model_dialog", autospec=True, side_effect=fake_manual), \
                     mock.patch.object(llm_api.LLMApi, "_chat_completions", side_effect=AssertionError("real LLM call")), \
                     mock.patch("gui.story_suno_dialog.messagebox.showerror") as show_error:
                    story2 = {"id": "s2", "story_id": "s2", "title": "手动故事", "summary": "江南小桥"}
                    win2 = open_story_suno_dialog(root, story2, persist_fn=lambda vd: True)
                    win2.withdraw()
                    c2 = win2._suno_ctl
                    self.assertEqual(c2["vars"]["llm"].get(), "手动窗口（免费）")
                    self.assertEqual(tuple(c2["widgets"]["llm_cb"].cget("values"))[0], "手动窗口（免费）")
                    self.assertEqual(manual_prefs, {})

                    def click(button, reply):
                        manual_replies.append(reply if reply is None or isinstance(reply, str) else json.dumps(reply, ensure_ascii=False))
                        c2["widgets"][button].invoke()
                        end = time.time() + 5.0
                        while c2["state"]["busy"] and time.time() < end:
                            root.update()
                            time.sleep(0.02)
                        root.update()
                        self.assertFalse(c2["state"]["busy"])

                    click("btn_recommend", '推荐：{"region":"中国","style":"江南","emotion":"平静","vocal":"女声",}')
                    self.assertEqual(c2["vars"]["music_style"].get(), "江南")
                    click("btn_generate", {"title": "小桥", "style": "Warm Jiangnan folk music", "lyrics": "[Verse 1]\n小桥流水"})
                    self.assertEqual(c2["vars"]["title"].get(), "小桥")
                    click("btn_rewrite_lyrics", {"lyrics": "[Verse 1]\n新歌词"})
                    self.assertEqual(c2["widgets"]["lyrics"].get("1.0", "end-1c"), "[Verse 1]\n新歌词")

                    for button in ("btn_recommend", "btn_generate", "btn_rewrite_lyrics"):
                        click(button, None)
                        self.assertIn("已取消", c2["vars"]["status"].get())
                        self.assertEqual(c2["widgets"]["lyrics"].get("1.0", "end-1c"), "[Verse 1]\n新歌词")
                    show_error.assert_not_called()
                    self.assertEqual(len(manual_dialogs), 6)
                    self.assertTrue(all(m == llm_api.MANUAL and main for m, main in manual_dialogs))
                    self.assertEqual(story2["suno_music"]["llm"], "manual")

                    llm_cb = c2["widgets"]["llm_cb"]
                    llm_cb.set("Strata (本机)")
                    llm_cb.event_generate("<<ComboboxSelected>>")
                    root.update()
                    self.assertEqual(story2["suno_music"]["llm"], "strata")
                    c2["save_and_close"](quiet=True)
                    root.update()

                    manual_prefs[ss.SUNO_LLM_PREF_KEY] = "deepseek"
                    manual_prefs[ss.SUNO_LLM_MIGRATION_PREF_KEY] = ss.SUNO_LLM_MIGRATION_VERSION
                    win3 = open_story_suno_dialog(root, story2, persist_fn=lambda vd: True)
                    win3.withdraw()
                    self.assertEqual(win3._suno_ctl["vars"]["llm"].get(), "Strata (本机)")
                    win3._suno_ctl["save_and_close"](quiet=True)
                    win4 = open_story_suno_dialog(
                        root, {"id": "s4", "story_id": "s4", "title": "旧偏好", "summary": "故事"},
                        persist_fn=lambda vd: True,
                    )
                    win4.withdraw()
                    self.assertEqual(win4._suno_ctl["vars"]["llm"].get(), ss.LLM_KEY_TO_LABEL["deepseek"])
                    win4._suno_ctl["save_and_close"](quiet=True)

        finally:
            _close_tk_root(root)




class StorySunoT529Test(unittest.TestCase):
    def test_13_regions_81_styles_and_66_classics(self):
        self.assertEqual(len(ss.AREA_OPTIONS), 13)
        self.assertEqual(len(ss.STYLE_OPTIONS), 81)
        self.assertEqual(len(ss.CLASSIC_CATALOG), 66)
        self.assertIn("武侠音乐", ss.styles_of_area("香港"))
        self.assertNotIn("武侠（山川）", ss.styles_of_area("大陆"))
        self.assertIn("古风", ss.styles_of_area("大陆"))
        singers_blob = " ".join(c["singer"] for c in ss.CLASSIC_CATALOG)
        self.assertIn("Susana Baca", singers_blob)
        self.assertNotIn("Mercedes Sosa", singers_blob)
        self.assertNotIn("Chavela Vargas", singers_blob)
        male_tw = [c for c in ss.CLASSIC_CATALOG if c["style"] == "都会叙事抒情（李宗盛流派）" and "男声" in c["label"]][0]
        self.assertIn("张信哲", male_tw["singer"])
        self.assertIn("齐秦", male_tw["singer"])
        self.assertIn("李宗盛", male_tw["singer"])
        self.assertNotIn("周华健", male_tw["singer"])
        for c in ss.CLASSIC_CATALOG:
            self.assertEqual(ss.strip_artist_names_from_style(c["suno"]), c["suno"], c["label"])
            self.assertLessEqual(len(c["suno"]), 255, c["label"])

    def test_v2_migration_and_legacy_layering_migration(self):
        cases = [
            (("中国", "港风"), ("香港", "经典粤语情歌")),
            (("中国", "武侠（山川）"), ("香港", "武侠音乐")),
            (("中国", "江南"), ("大陆", "江南")),
            (("日韩", "韩国现代"), ("韩国", "现代 K-Pop")),
            (("日韩", "韩国传统"), ("韩国", "韩国传统")),
            (("日韩", "昭和"), ("日本", "昭和歌谣")),
            (("日韩", "日本现代"), ("日本", "日本现代/动漫")),
        ]
        for (old_r, old_s), expected in cases:
            row = {"title": "测试", "suno_music": {"schema": 2, "region": old_r, "music_style": old_s, "layering": "先抑后扬"}}
            loaded = ss.load_story_suno(row)
            self.assertEqual((loaded["region"], loaded["music_style"]), expected, (old_r, old_s))
            self.assertEqual(loaded["layering"], "故事情感")
            self.assertEqual(loaded["classic"], ss.CLASSIC_NONE)
        for old_l, new_l in ss.LEGACY_LAYERING_MAP.items():
            self.assertEqual(ss.normalize_layering(old_l), new_l)

    def test_layering_catalog_poetic_ordering_and_auto_vocal(self):
        self.assertEqual(len(ss.LAYERING_OPTIONS), 11)
        for name, meta in ss.LAYERING_CATALOG.items():
            self.assertTrue(meta["desc_zh"], name)
            self.assertTrue(meta["en_structure"], name)
            self.assertIn("[Verse", meta["lyric_instruction"], name)
            self.assertIn("[Chorus]", meta["lyric_instruction"], name)
        for st in ("古风", "中国风", "中国传统"):
            self.assertEqual(ss.layering_choices_for_style(st)[:2], ["唐诗体", "宋词体"])
        self.assertNotEqual(ss.layering_choices_for_style("经典粤语情歌")[:2], ["唐诗体", "宋词体"])
        self.assertEqual(ss.layering_auto_vocal("引导反思·对唱"), "男女对唱")

    def test_recommend_anchoring_and_artist_stripping_and_prompts(self):
        cls_label = "邓丽君脉络 · 小调温婉抒情"
        anchors = {"region": "台湾", "style": "台湾情感歌曲（含小调）", "classic": cls_label}
        sys_p, _ = ss.build_recommend_prompts("一段心理疗愈故事", anchors=anchors)
        self.assertIn("LOCKED USER ANCHORS", sys_p)
        self.assertIn(cls_label, sys_p)
        drifted = json.dumps({
            "region": "日本", "style": "昭和歌谣", "classic": "演歌殿堂 · 沧桑人生大歌",
            "emotion": "悲伤→安慰", "rhythm": "小调舒缓", "layering": "引导反思·对唱",
            "vocal": "自动", "main_instruments": "钢琴、二胡", "aux": "弦乐组",
            "reason": "温柔疗愈",
        }, ensure_ascii=False)
        rec = ss.parse_recommend_response(drifted, anchors=anchors)
        self.assertEqual(rec["region"], "台湾")
        self.assertEqual(rec["music_style"], "台湾情感歌曲（含小调）")
        self.assertEqual(rec["classic"], cls_label)
        self.assertEqual(rec["vocal"], "男女对唱")

        arr = ss.compute_auto_arrangement_v2("台湾情感歌曲（含小调）", "温馨", "小调舒缓", "关怀问候")
        g_sys, g_usr = ss.build_generate_prompts(
            "一段温柔对话", "台湾", "温馨", "小调舒缓", "中文", "女声", arr,
            music_style="台湾情感歌曲（含小调）", classic=cls_label, layering="关怀问候",
        )
        self.assertIn(ss.GLOBAL_LYRIC_RULES, g_sys)
        self.assertIn(ss.CLASSIC_BY_LABEL[cls_label]["suno"], g_sys)
        self.assertIn(ss.CLASSIC_BY_LABEL[cls_label]["lyric_craft"], g_sys)
        self.assertIn("经典流派参考", g_usr)

        def fake_llm(_p, _s, _u):
            return json.dumps({
                "title": "月光来信",
                "style": "Warm 1970s ballad in the style of Teresa Teng and 邓丽君, silky female vocal, piano",
                "lyrics": "[Verse 1]\n月光落在窗前\n[Chorus]\n轻轻问候你",
            }, ensure_ascii=False)
        out = ss.generate_suno_pair(
            "grok", "温柔问候", "台湾", "温馨", "小调舒缓", "中文", "女声", arr,
            caller=fake_llm, music_style="台湾情感歌曲（含小调）", classic=cls_label, layering="关怀问候",
        )
        self.assertNotIn("Teresa Teng", out["style"])
        self.assertNotIn("邓丽君", out["style"])

        r_sys, _ = ss.build_rewrite_lyrics_prompts(
            "温柔问候", out["style"], out["lyrics"], "中文", "女声",
            layering="关怀问候", classic=cls_label,
        )
        self.assertIn(ss.GLOBAL_LYRIC_RULES, r_sys)
        self.assertIn("关怀问候", r_sys)
        self.assertIn(cls_label, r_sys)


class StorySunoT536ClassicDetailsTest(unittest.TestCase):
    EXPECTED = [
        ("台式小清新（童趣调皮民谣流行）", "台湾", "校园民歌", "赵咏华", "female"),
        ("华语节奏蓝调 / 新灵魂（陶喆系）", "台湾", "都会叙事抒情（李宗盛流派）", "陶喆", "male"),
        ("少男少女偶像（小虎队年代）", "台湾", "台湾情感歌曲（含小调）", "小虎队", "male vocal group"),
        ("张国荣系 · 魅力优雅戏剧感性男声", "香港", "经典粤语情歌", "张国荣", "male"),
        ("张学友系 · 温暖深情力量抒情", "香港", "经典粤语情歌", "张学友", "male"),
        ("陈慧娴系 · 甜美纯净温柔粤语情歌", "香港", "经典粤语情歌", "陈慧娴", "feminine"),
        ("林忆莲系 · 都会气声与灵魂力量", "香港", "经典粤语情歌", "林忆莲", "female"),
        ("昭和少女偶像", "日本", "昭和歌谣", "松田圣子", "female"),
    ]

    def test_new_detailed_classics_and_prompts(self):
        base_keys = {"label", "region", "style", "singer", "songs", "vocal", "arrangement", "suno", "lyric_craft"}
        self.assertEqual(len(ss.CLASSIC_CATALOG), 66)
        self.assertEqual(len(ss.CLASSIC_BY_LABEL), 66)
        for label, region, style, singer, voice in self.EXPECTED:
            with self.subTest(label=label):
                c = ss.classic_info(label)
                self.assertIsNotNone(c)
                self.assertEqual(set(c), base_keys)
                self.assertEqual((c["region"], c["style"]), (region, style))
                self.assertEqual(ss.STYLE_AREA[style], region)
                self.assertIn(singer, c["singer"])
                self.assertIn(label, ss.classics_for_style(style))
                self.assertEqual(ss.normalize_classic(label, style), label)
                self.assertTrue(all(isinstance(v, str) and v.strip() for v in c.values()))
                for part in ("默认人声", "音域与声区", "颤音与转音", "咬字", "气息", "动态", "主歌", "预副歌", "副歌", "桥段"):
                    self.assertIn(part, c["vocal"])
                self.assertTrue(c["suno"].isascii())
                self.assertIn(voice, c["suno"].lower())
                self.assertLessEqual(len(c["suno"]), 255)
                self.assertEqual(ss.strip_artist_names_from_style(c["suno"]), c["suno"])
                self.assertNotRegex(
                    c["suno"].lower(),
                    r"\b(piano|guitar|drums?|bass|sax\w*|harmonica|flute|synth\w*|strings)\b",
                )

                main, aux = "二胡、钟琴", "弦乐组"
                arr = ss.compute_auto_arrangement_v2(
                    style, "温馨", ss.rhythm_choices_for_style(style)[0], "关怀问候",
                    main_instruments=main, aux=aux,
                )
                gen, _ = ss.build_generate_prompts(
                    "一段温柔对话", region, "温馨", ss.rhythm_choices_for_style(style)[0],
                    "中文", "女声", arr, music_style=style, classic=label,
                    main_instruments=main, aux=aux,
                )
                self.assertIn(c["suno"], gen)
                self.assertIn(c["lyric_craft"], gen)
                self.assertIn("WITHOUT changing the chosen instruments", gen)
                rewrite, _ = ss.build_rewrite_lyrics_prompts(
                    "温柔对话", c["suno"], "[Chorus]\n轻轻问候你", "中文", "女声", classic=label,
                )
                self.assertIn(c["lyric_craft"], rewrite)

        songs = ss.classic_info(self.EXPECTED[0][0])["songs"]
        self.assertTrue(songs.startswith("《早餐》(1994)、《100个求婚的理由》"))

    def test_new_classic_artist_and_song_names_are_stripped(self):
        names = [
            "赵咏华", "趙詠華", "Cyndi Chaw", "Cyndi Chao", "陶喆", "David Tao",
            "张国荣", "张学友", "陈慧娴", "林忆莲", "Priscilla Chan", "Sandy Lam",
            "松田圣子", "Seiko Matsuda", "小虎队", "The Little Tigers",
            "早餐", "100个求婚的理由", "最浪漫的事", "爱很简单", "普通朋友", "找自己",
            "千千阙歌", "赤いスイートピー", "青苹果乐园",
        ]
        for name in names:
            with self.subTest(name=name):
                cleaned = ss.strip_artist_names_from_style(f"warm vocal, {name}, soft reverb")
                self.assertNotIn(name, cleaned)
                self.assertIn("warm vocal", cleaned)
                self.assertIn("soft reverb", cleaned)

class StorySunoT543T545Test(unittest.TestCase):
    NEW_LABELS = [
        "林志炫系 · 华丽高亢的美声流行男声",
        "费玉清系 · 温润含笑的抒情男声",
        "戴佩妮系 · 清新独立的生活叙事女声",
        "郑中基系 · 松弛戏谑的都市粤语男声",
        "苏芮系 · 炽热豪放的力量女声",
        "黄小琥系 · 磁性成熟的灵魂叙事女声",
        "娃娃（金智娟）系 · 清澈执着的台湾情歌女声",
        "慕容晓晓系 · 黄梅戏韵流行女声",
        "中岛美嘉系 · 清冷感伤的现代日语女声",
        "夏川里美系 · 纯净治愈的冲绳民谣女声",
        "吉普赛王系 · 热烈欢快的西班牙弗拉门科朗巴",
        "路易斯·阿姆斯特朗系 · 沙哑温暖的新奥尔良爵士",
        "Laufey系 · 复古浪漫的现代爵士女声",
        "路易斯·冯西系 · 热情浪漫的拉丁流行男声",
        "莉安·莱姆斯系 · 明亮辽阔的乡村流行女声",
        "惠妮·休斯顿系 · 宏伟的福音力量女声",
        "玛丽亚·凯莉系 · 华丽转音的节奏蓝调女声",
        "迈克尔·杰克逊系 · 灵动节奏与温柔假声",
        "莱昂纳尔·里奇系 · 温厚浪漫的灵魂抒情男声",
        "莎拉·麦克拉克兰系 · 空灵温柔的治愈女声"
]

    def _gen(self, region, style, classic="", vocal="女声", caller=None):
        rhythm = ss.rhythm_choices_for_style(style)[0]
        arr = ss.compute_auto_arrangement_v2(
            style, "温馨", rhythm, "故事叙事", main_instruments="二胡、钟琴", aux="弦乐组",
        )
        return dict(
            provider="deepseek", content_text="一段温暖的回忆", region=region, emotion="温馨",
            rhythm=rhythm, language="中文", vocal=vocal, arrangement=arr,
            music_style=style, classic=classic, layering="故事叙事",
            main_instruments="二胡、钟琴", aux="弦乐组",
        )

    @staticmethod
    def _prompt(kw):
        args = [kw[k] for k in ("content_text", "region", "emotion", "rhythm", "language", "vocal", "arrangement")]
        extra = {k: kw[k] for k in ("music_style", "classic", "layering", "main_instruments", "aux")}
        return ss.build_generate_prompts(*args, **extra)

    @staticmethod
    def _fake(provider, system, user):
        return json.dumps({
            "title": "回忆",
            "style": "Warm melodic love ballad, gentle emotional vocals, erhu and glockenspiel, gradual opening, tender ending.",
            "lyrics": "[Intro - Soft]\n\n[Verse 1]\n微风轻轻吹过来\n\n[Chorus]\n等你回到我身边\n\n[Outro]",
        }, ensure_ascii=False)

    def test_added_classics_structure_and_filtering(self):
        self.assertEqual(len(ss.CLASSIC_CATALOG), 66)
        self.assertEqual(len(ss.CLASSIC_BY_LABEL), 66)
        keys = {"label", "region", "style", "singer", "songs", "vocal", "arrangement", "suno", "lyric_craft"}
        for label in self.NEW_LABELS:
            with self.subTest(label=label):
                c = ss.classic_info(label)
                self.assertIsNotNone(c)
                self.assertEqual(set(c), keys)
                self.assertTrue(all(isinstance(v, str) and v.strip() for v in c.values()))
                self.assertEqual(ss.STYLE_AREA[c["style"]], c["region"])
                self.assertIn(label, ss.classics_for_style(c["style"]))
                for part in ("默认人声", "音域与声区", "颤音与转音", "咬字", "气息", "动态", "主歌", "预副歌", "副歌", "桥段"):
                    self.assertIn(part, c["vocal"])
                self.assertTrue(c["suno"].isascii())
                self.assertLessEqual(len(c["suno"]), 255)
                self.assertEqual(ss.strip_artist_names_from_style(c["suno"]), c["suno"])
                self.assertNotRegex(c["suno"].lower(), r"\b(piano|guitar|drums?|bass|sax\w*|harmonica|flute|synth\w*|strings)\b")
                gen, _ = self._prompt(self._gen(c["region"], c["style"], label))
                self.assertIn(c["suno"], gen)
        for name in (
            "林志炫", "费玉清", "戴佩妮", "郑中基", "苏芮", "黄小琥", "金智娟", "慕容晓晓",
            "中岛美嘉", "夏川里美", "Gipsy Kings", "Louis Armstrong", "Laufey", "Luis Fonsi",
            "LeAnn Rimes", "Whitney Houston", "Mariah Carey", "Michael Jackson", "Lionel Richie",
            "Sarah McLachlan", "烟花易冷", "Despacito",
        ):
            cleaned = ss.strip_artist_names_from_style(f"warm vocal, {name}, soft reverb")
            self.assertNotIn(name, cleaned)

    def test_hong_kong_base_rule_all_classics_and_automatic(self):
        cue = ss.HK_MODERN_BASE_CUE
        self.assertIn("no Japanese kayokyoku/enka/city-pop flavor", cue)
        self.assertIn("contemporary drums and groove", cue)
        choices = ss.classics_for_style("经典粤语情歌") + [""]
        self.assertIn(ss.CLASSIC_NONE, choices)
        for classic in choices:
            for vocal in ("女声", "纯音乐"):
                with self.subTest(classic=classic, vocal=vocal):
                    kw = self._gen("香港", "经典粤语情歌", classic, vocal)
                    system, user = self._prompt(kw)
                    self.assertIn(cue, system)
                    self.assertIn(ss.HK_MODERN_SECTION_CUE, system)
                    self.assertIn(ss.instruments_to_english("二胡、钟琴"), user)
                    self.assertEqual(kw["arrangement"]["front_instruments"], ss.compute_auto_arrangement_v2(
                        "经典粤语情歌", "温馨", kw["rhythm"], "故事叙事",
                        main_instruments="二胡、钟琴", aux="弦乐组",
                    )["front_instruments"])
                    res = ss.generate_suno_pair(caller=self._fake, **kw)
                    self.assertEqual(res["style"].count(cue), 1)
                    self.assertIn(ss.HK_MODERN_SECTION_CUE, res["lyrics"])
                    self.assertLessEqual(len(res["style"]), ss.STYLE_HARD_MAX)
                    rewrite, _ = ss.build_rewrite_lyrics_prompts(
                        "回忆", "warm ballad", "[Chorus]\n你好", "中文", vocal,
                        classic=classic, music_style="经典粤语情歌",
                    )
                    self.assertIn(cue, rewrite)
                    self.assertIn(ss.HK_MODERN_SECTION_CUE, rewrite)

        shortened, _ = ss.build_style_shorten_prompts(
            cue, base_rule=ss.style_base_rule("香港", "经典粤语情歌"),
        )
        self.assertIn(cue, shortened)

        def long_fake(provider, system, user):
            if "Rewrite the given English Suno Styles" in system:
                self.assertIn(cue, system)
                return "Shortened warm Hong Kong ballad."
            return json.dumps({"title": "回忆", "style": "A" * 1050, "lyrics": "[Chorus]\n你好"}, ensure_ascii=False)

        res = ss.generate_suno_pair(caller=long_fake, **self._gen("香港", "经典粤语情歌"))
        self.assertTrue(res["style_rewritten"])
        self.assertIn(cue, res["style"])
        rewritten = ss.rewrite_suno_lyrics(
            "deepseek", "回忆", res["style"], "[Chorus]\n你好", "中文", "女声",
            caller=lambda *a: json.dumps({"lyrics": "[Chorus]\n你好"}, ensure_ascii=False),
        )
        self.assertIn(ss.HK_MODERN_SECTION_CUE, rewritten)

    def test_japanese_styles_keep_their_own_flavor(self):
        for style in ss.styles_of_area("日本"):
            for classic in ss.classics_for_style(style):
                with self.subTest(style=style, classic=classic):
                    kw = self._gen("日本", style, classic)
                    system, user = self._prompt(kw)
                    self.assertNotIn(ss.HK_MODERN_BASE_CUE, system + user)
                    self.assertNotIn(ss.HK_MODERN_SECTION_CUE, system + user)
                    res = ss.generate_suno_pair(caller=self._fake, **kw)
                    self.assertNotIn(ss.HK_MODERN_BASE_CUE, res["style"])
                    self.assertNotIn(ss.HK_MODERN_SECTION_CUE, res["lyrics"])
                    rewrite, _ = ss.build_rewrite_lyrics_prompts(
                        "回忆", res["style"], res["lyrics"], "日语", "女声",
                        classic=classic, music_style=style,
                    )
                    self.assertNotIn(ss.HK_MODERN_BASE_CUE, rewrite)
        self.assertIsNone(ss.style_base_rule("香港", "港乐日流（日语翻唱）"))

    def test_layering_structure_rhyme_registers_and_compatibility(self):
        expected = {
            "故事情感": "诗歌体", "故事叙事": "口语体", "平铺直叙→高潮": "口语体",
            "关怀问候": "口语体", "引导反思·对唱": "诗歌体", "简单心情": "口语体",
            "励志呐喊": "诗歌体", "祷告/默想": "诗歌体", "渐弱余韵": "诗歌体",
            "唐诗体": "诗歌体", "宋词体": "诗歌体",
        }
        self.assertEqual(set(expected), set(ss.LAYERING_OPTIONS))
        for mode, register in expected.items():
            with self.subTest(mode=mode):
                meta = ss.LAYERING_CATALOG[mode]
                self.assertEqual(meta["register"], register)
                self.assertIn("Per section:", meta["lyric_instruction"])
                self.assertIn("Repeat points:", meta["lyric_instruction"])
                label = ss.layering_display(mode)
                self.assertEqual(label, f"{mode}（{register}）")
                self.assertEqual(ss.normalize_layering(mode), mode)
                self.assertEqual(ss.normalize_layering(label), mode)
                for value in (mode, label):
                    kw = self._gen("台湾", "台湾情感歌曲（含小调）")
                    kw["layering"] = value
                    gen, _ = self._prompt(kw)
                    rewrite, _ = ss.build_rewrite_lyrics_prompts(
                        "回忆", "warm ballad", "[Chorus]\n你好", "中文", "女声", layering=value,
                    )
                    for prompt in (gen, rewrite):
                        self.assertIn(meta["lyric_instruction"], prompt)
                        self.assertIn(ss.LYRIC_REGISTERS[register], prompt)
                        self.assertIn("MUST ALWAYS rhyme, naturally and smoothly", prompt)
                        self.assertIn("NEVER write 文章体", prompt)
                        self.assertIn("every narrative beat must be told in one or two lines", prompt)
                    loaded = ss.load_story_suno({"suno_music": {
                        "schema": 2, "region": "台湾", "music_style": "台湾情感歌曲（含小调）", "layering": value,
                    }})
                    self.assertEqual(loaded["layering"], mode)
        for old, new in ss.LEGACY_LAYERING_MAP.items():
            self.assertEqual(ss.normalize_layering(old), new)
        rewrite, _ = ss.build_rewrite_lyrics_prompts("回忆", "warm ballad", "", "中文", "女声")
        self.assertIn(ss.GLOBAL_LYRIC_RULES, rewrite)
        instrumental, _ = self._prompt(self._gen("日本", "昭和歌谣", vocal="纯音乐"))
        self.assertNotIn(ss.GLOBAL_LYRIC_RULES, instrumental)


class StorySunoT547AmericanRegionTest(unittest.TestCase):
    @staticmethod
    def _label(prefix):
        matches = [c["label"] for c in ss.CLASSIC_CATALOG if c["label"].startswith(prefix)]
        assert len(matches) == 1, (prefix, matches)
        return matches[0]

    def _load(self, region, style, classic=ss.CLASSIC_NONE):
        return ss.load_story_suno({"suno_music": {
            "schema": 2, "region": region, "music_style": style, "classic": classic,
            "main_instruments": "二胡、钟琴", "aux": "弦乐组",
        }})

    def test_american_styles_and_classic_filtering(self):
        expected = {
            "美国民谣（综合）": [],
            "美国西部牛仔": ["莉安·莱姆斯系"],
            "美国爵士": ["经典爵士女声", "路易斯·阿姆斯特朗系", "Laufey系"],
            "夏威夷": [],
            "灵魂乐 / R&B": ["惠妮·休斯顿系", "玛丽亚·凯莉系", "莱昂纳尔·里奇系"],
            "流行舞曲 / 迪斯科": ["迈克尔·杰克逊系", "葛洛丽雅·盖纳系", "Village People系"],
            "流行抒情": ["莎拉·麦克拉克兰系"],
            "现代流行": ["魔力红系", "Shawn Mendes与Camila Cabello系", "Owl City与Carly Rae Jepsen系"],
            "独立流行": ["Billie Eilish系", "Conan Gray系"],
            "电影动画歌曲": ["Peabo Bryson与Regina Belle系", "Vanessa Williams系"],
        }
        self.assertEqual(list(ss.styles_of_area("美国")), list(expected))
        self.assertNotIn("灵魂乐", ss.STYLE_OPTIONS)
        self.assertNotIn("灵魂乐 / R&B", ss.styles_of_area("电影/氛围"))
        self.assertIn("治愈/新世纪", ss.styles_of_area("电影/氛围"))
        for style, prefixes in expected.items():
            with self.subTest(style=style):
                labels = [self._label(p) for p in prefixes]
                self.assertEqual(ss.classics_for_style(style), [ss.CLASSIC_NONE] + labels)
                info = ss._STYLE_INFO[style]
                self.assertEqual(len(next(s for s in ss.STYLE_TREE["美国"] if s[0] == style)), 8)
                for label in labels:
                    c = ss.classic_info(label)
                    self.assertEqual((c["region"], c["style"]), ("美国", style))
                    self.assertEqual(ss.normalize_classic(label, style), label)
                    self.assertEqual(ss.normalize_classic(label, "治愈/新世纪"), ss.CLASSIC_NONE)
                if style not in ("美国民谣（综合）", "美国西部牛仔", "美国爵士", "夏威夷"):
                    for inst in info["main_zh"].split("、") + [info["aux"]]:
                        self.assertIn(inst, ss.INSTRUMENT_BY_ZH)
                        self.assertIn(style, ss.INSTRUMENT_BY_ZH[inst]["tags"], (style, inst))
        self.assertIn("北美", ss.classic_info(self._label("莎拉·麦克拉克兰系"))["vocal"])

    def test_saved_soul_and_moved_classics_migrate(self):
        plain = self._load("电影/现代", "灵魂乐")
        self.assertEqual((plain["region"], plain["music_style"]), ("美国", "灵魂乐 / R&B"))
        self.assertEqual(plain["main_instruments"], "二胡、钟琴")
        self.assertEqual(ss.normalize_style("灵魂乐"), "灵魂乐 / R&B")
        self.assertEqual(ss.classics_for_style("灵魂乐"), ss.classics_for_style("灵魂乐 / R&B"))
        cases = [
            ("灵魂乐", "惠妮·休斯顿系", "灵魂乐 / R&B"),
            ("灵魂乐", "玛丽亚·凯莉系", "灵魂乐 / R&B"),
            ("灵魂乐", "莱昂纳尔·里奇系", "灵魂乐 / R&B"),
            ("灵魂乐", "迈克尔·杰克逊系", "流行舞曲 / 迪斯科"),
            ("治愈/新世纪", "莎拉·麦克拉克兰系", "流行抒情"),
        ]
        for old_style, prefix, new_style in cases:
            with self.subTest(classic=prefix):
                label = self._label(prefix)
                loaded = self._load("电影/现代", old_style, label)
                self.assertEqual((loaded["region"], loaded["music_style"], loaded["classic"]),
                                 ("美国", new_style, label))
                detail = {}
                ss.save_story_suno(detail, loaded)
                again = ss.load_story_suno(detail)
                self.assertEqual((again["region"], again["music_style"], again["classic"]),
                                 ("美国", new_style, label))
                anchors = {"region": "电影/现代", "style": old_style, "classic": label}
                self.assertEqual(ss._normalize_anchors(anchors),
                                 {"region": "美国", "style": new_style, "classic": label})
                rec = ss.parse_recommend_response(json.dumps({
                    "region": "电影/现代", "style": old_style, "classic": label, "emotion": "温馨",
                }, ensure_ascii=False))
                self.assertEqual((rec["region"], rec["music_style"], rec["classic"]),
                                 ("美国", new_style, label))
        healing = self._load("电影/现代", "治愈/新世纪")
        self.assertEqual((healing["region"], healing["music_style"]), ("电影/氛围", "治愈/新世纪"))
        self.assertEqual(ss._normalize_anchors({"region": "电影/现代", "style": "灵魂乐"}),
                         {"region": "美国", "style": "灵魂乐 / R&B"})

    def test_new_american_classics_details_names_and_recommendations(self):
        prefixes = [
            "葛洛丽雅·盖纳系", "Village People系", "魔力红系", "Shawn Mendes与Camila Cabello系",
            "Owl City与Carly Rae Jepsen系", "Billie Eilish系", "Conan Gray系",
            "Peabo Bryson与Regina Belle系", "Vanessa Williams系",
        ]
        keys = {"label", "region", "style", "singer", "songs", "vocal", "arrangement", "suno", "lyric_craft"}
        for prefix in prefixes:
            with self.subTest(classic=prefix):
                label = self._label(prefix)
                c = ss.classic_info(label)
                self.assertEqual(set(c), keys)
                self.assertTrue(all(isinstance(v, str) and v.strip() for v in c.values()))
                for part in ("默认人声", "音域与声区", "颤音与转音", "咬字", "气息", "动态", "主歌", "预副歌", "副歌", "桥段"):
                    self.assertIn(part, c["vocal"])
                self.assertTrue(c["suno"].isascii())
                self.assertLessEqual(len(c["suno"]), 255)
                self.assertEqual(ss.strip_artist_names_from_style(c["suno"]), c["suno"])
                self.assertNotRegex(c["suno"].lower(),
                                    r"\b(piano|guitar|drums?|bass|sax\w*|harmonica|flute|synth\w*|strings)\b")
                if "对唱" in c["singer"]:
                    self.assertIn("male-female duet", c["suno"])
                style = c["style"]
                rhythm = ss.rhythm_choices_for_style(style)[0]
                arr = ss.compute_auto_arrangement_v2(style, "温馨", rhythm, "故事情感")
                prompt, _ = ss.build_generate_prompts(
                    "一段温暖的回忆", "美国", "温馨", rhythm, "English", "自动", arr,
                    music_style=style, classic=label,
                )
                self.assertIn(c["suno"], prompt)
                self.assertIn(c["lyric_craft"], prompt)
                self.assertNotIn(ss.HK_MODERN_BASE_CUE, prompt)
                anchors = {"region": "美国", "style": style, "classic": label}
                rec = ss.parse_recommend_response(json.dumps({
                    "region": "日本", "style": "昭和歌谣", "emotion": "温馨",
                }, ensure_ascii=False), anchors=anchors)
                self.assertEqual((rec["region"], rec["music_style"], rec["classic"]), ("美国", style, label))
                recommend, _ = ss.build_recommend_prompts("一段温暖的回忆", anchors=anchors)
                self.assertIn(label, recommend)
        for name in (
            "Gloria Gaynor", "I Will Survive", "Village People", "YMCA", "Maroon 5", "《Sugar》",
            "Shawn Mendes", "Camila Cabello", "Señorita", "Owl City", "Carly Rae Jepsen", "《Good Time》",
            "Billie Eilish", "BIRDS OF A FEATHER", "Conan Gray", "《Heather》", "Peabo Bryson",
            "Regina Belle", "A Whole New World", "Vanessa Williams", "Colors Of The Wind",
        ):
            with self.subTest(name=name):
                cleaned = ss.strip_artist_names_from_style(f"warm vocal, {name}, soft reverb")
                self.assertNotIn(name.lower(), cleaned.lower())
                self.assertIn("warm vocal", cleaned)


class StorySunoT548RegionRestructureTest(unittest.TestCase):
    WORLD = ["埃及", "非洲草原", "西非古韵", "北非·摩洛哥", "中东·阿拉伯", "波斯", "土耳其"]
    MODERN = ["电子/电音", "激烈律动", "宇宙/科技感", "嘻哈说唱", "Trap", "电子舞曲 EDM",
              "Future Bass", "Lo-fi 嘻哈", "Hyperpop", "Phonk", "Afrobeats", "Synthwave"]
    FILM = ["电影史诗", "风光/广阔自然", "人间烟火/日常细腻", "Relax/休闲度假",
            "节日气氛", "清新自然/小桥流水", "治愈/新世纪", "通用现代"]

    def test_new_regions_and_style_definitions(self):
        self.assertNotIn("非洲", ss.AREA_OPTIONS)
        self.assertNotIn("电影/现代", ss.AREA_OPTIONS)
        self.assertEqual(list(ss.styles_of_area("古韵·世界")), self.WORLD)
        self.assertEqual(list(ss.styles_of_area("现代引领")), self.MODERN)
        self.assertEqual(list(ss.styles_of_area("电影/氛围")), self.FILM)
        self.assertNotIn("灵魂乐 / R&B", ss.styles_of_area("电影/氛围"))
        for area in ("古韵·世界", "现代引领", "电影/氛围"):
            for style, row in zip(ss.styles_of_area(area), ss.STYLE_TREE[area]):
                with self.subTest(style=style):
                    self.assertEqual(len(row), 8)
                    info = ss._STYLE_INFO[style]
                    self.assertEqual(len(info["main_zh"].split("、")), len(info["main_en"].split(",")))
                    self.assertIn(info["aux"], ss.AUX_OPTIONS)
                    english = " ".join((info["main_en"], info["melody"], info["vocabulary"], info["en_style"]))
                    self.assertTrue(all(ord(ch) < 128 for ch in english), english)
                    self.assertEqual(ss.strip_artist_names_from_style(english), english)
                    for inst in info["main_zh"].split("、"):
                        self.assertTrue(ss.lookup_instrument(inst), (style, inst))
        for name, style in (
            ("科拉琴", "西非古韵"), ("巴拉风", "西非古韵"), ("金贝鼓", "西非古韵"),
            ("甘布里琴", "北非·摩洛哥"), ("克拉凯布铁板", "北非·摩洛哥"),
            ("乌德琴", "中东·阿拉伯"), ("卡农琴", "中东·阿拉伯"), ("奈伊笛", "中东·阿拉伯"),
            ("杜姆贝克鼓", "中东·阿拉伯"), ("桑图尔", "波斯"), ("塔尔琴", "波斯"),
            ("卡曼恰", "波斯"), ("通巴克鼓", "波斯"), ("萨兹琴", "土耳其"),
        ):
            self.assertIn(style, ss.INSTRUMENT_BY_ZH[name]["tags"], (name, style))
        for c in ss.CLASSIC_CATALOG:
            self.assertEqual(ss.STYLE_AREA[c["style"]], c["region"], c["label"])

    def test_saved_stories_anchors_and_recommendations_migrate(self):
        cases = [
            ("非洲", "埃及", "古韵·世界", "埃及"),
            ("非洲", "非洲草原", "古韵·世界", "非洲草原"),
            ("非洲", "", "古韵·世界", "非洲草原"),
            ("亚洲", "阿拉伯", "古韵·世界", "中东·阿拉伯"),
            ("亚洲", "波斯", "古韵·世界", "波斯"),
            ("电影/现代", "电子/电音", "现代引领", "电子/电音"),
            ("电影/现代", "激烈律动", "现代引领", "激烈律动"),
            ("电影/现代", "宇宙/科技感", "现代引领", "宇宙/科技感"),
            ("电影/现代", "电影史诗", "电影/氛围", "电影史诗"),
            ("电影/现代", "", "电影/氛围", "电影史诗"),
        ]
        for old_area, old_style, area, style in cases:
            with self.subTest(old_area=old_area, old_style=old_style):
                classics = ss.classics_for_style(style)
                classic = classics[1] if len(classics) > 1 else ss.CLASSIC_NONE
                row = {"suno_music": {"schema": 2, "region": old_area, "music_style": old_style,
                                     "classic": classic, "main_instruments": "二胡、钟琴"}}
                loaded = ss.load_story_suno(row)
                self.assertEqual((loaded["region"], loaded["music_style"], loaded["classic"]),
                                 (area, style, classic))
                self.assertEqual(loaded["main_instruments"], "二胡、钟琴")
                ss.save_story_suno(row, loaded)
                self.assertEqual((row["suno_music"]["region"], row["suno_music"]["music_style"]), (area, style))
                anchors = {"region": old_area}
                if old_style:
                    anchors["style"] = old_style
                if classic != ss.CLASSIC_NONE:
                    anchors["classic"] = classic
                normalized = ss._normalize_anchors(anchors)
                self.assertEqual(normalized["region"], area)
                if old_style:
                    self.assertEqual(normalized["style"], style)
                if classic != ss.CLASSIC_NONE:
                    self.assertEqual(normalized["classic"], classic)
                rec = ss.parse_recommend_response(json.dumps({
                    "region": old_area, "style": old_style, "classic": classic, "emotion": "温馨",
                }, ensure_ascii=False))
                self.assertEqual((rec["region"], rec["music_style"], rec["classic"]), (area, style, classic))

    def test_remembered_preferences_migrate(self):
        import types
        prefs = {
            "channel": "keep",
            "setting_region": "非洲",
            "story_suno_llm": "manual",
            "story_suno_llm_migration": 1,
            "story_suno_region": "非洲",
            "story_suno_style": "埃及",
            "story_suno_prefs": {"region": "电影/现代", "music_style": "电子/电音", "other": 3},
        }
        fake = types.SimpleNamespace(
            load_yt_tools_prefs=lambda: json.loads(json.dumps(prefs)),
            save_yt_tools_prefs=lambda changes: prefs.update(changes),
        )
        with mock.patch.dict("sys.modules", {"config": fake}):
            ss.migrate_preferred_llm()
            self.assertEqual(prefs["story_suno_region"], "古韵·世界")
            self.assertEqual(prefs["story_suno_prefs"],
                             {"region": "现代引领", "music_style": "电子/电音", "other": 3})
            self.assertEqual(prefs["setting_region"], "非洲")
            self.assertEqual(prefs["channel"], "keep")
            self.assertEqual(ss.migrate_music_region_preferences(), {})

    def test_rap_lyrics_and_instrumental_behavior(self):
        for style in ss.RAP_STYLES:
            with self.subTest(style=style):
                rhythm = ss.rhythm_choices_for_style(style)[0]
                arr = ss.compute_auto_arrangement_v2(style, "温馨", rhythm, "故事情感")
                gen, _ = ss.build_generate_prompts(
                    "夜晚的城市", "现代引领", "温馨", rhythm, "中文", "男声", arr,
                    music_style=style, layering="故事情感",
                )
                self.assertIn(ss.RAP_STYLES[style], gen)
                self.assertIn(ss.RAP_LYRIC_INSTRUCTION, gen)
                self.assertIn("口语体", ss.RAP_LYRIC_INSTRUCTION)
                rewrite, _ = ss.build_rewrite_lyrics_prompts(
                    "夜晚的城市", "rap music", "[Verse 1]\n夜色落下来", "中文", "男声",
                    layering="故事叙事", music_style=style,
                )
                self.assertIn(ss.RAP_LYRIC_INSTRUCTION, rewrite)
                instrumental, _ = ss.build_generate_prompts(
                    "夜晚的城市", "现代引领", "温馨", rhythm, "中文", "纯音乐", arr, music_style=style,
                )
                self.assertNotIn(ss.RAP_LYRIC_INSTRUCTION, instrumental)
                self.assertNotIn(ss.RAP_STYLES[style], instrumental)
        arr = ss.compute_auto_arrangement_v2("电影史诗", "温馨", ss.rhythm_choices_for_style("电影史诗")[0], "故事情感")
        gen, _ = ss.build_generate_prompts(
            "城市", "电影/氛围", "温馨", ss.rhythm_choices_for_style("电影史诗")[0],
            "中文", "女声", arr, music_style="电影史诗",
        )
        self.assertNotIn(ss.RAP_LYRIC_INSTRUCTION, gen)


if __name__ == "__main__":
    unittest.main()
