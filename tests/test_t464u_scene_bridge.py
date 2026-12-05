"""t464u: 场加工 / 场变换改名；另加一场以本场为重点；另加一场承接上一场 / 下一场（首尾图来自两边）；纯动作可加音效。"""
from __future__ import annotations

import ast
import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.test_video_speaker_semantics import _install_stubs  # noqa: E402


def _src(rel):
    return Path(ROOT, rel).read_text(encoding="utf-8-sig")


def _func(rel, name, ns, cls=None):
    src = _src(rel)
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            code = ast.get_source_segment(src, node)
            lines = code.splitlines()
            pad = len(lines[0]) - len(lines[0].lstrip())
            code = "\n".join(ln[pad:] if ln[:pad].strip() == "" else ln for ln in lines)
            exec(compile(code, rel, "exec"), ns)
            return ns[name]
    raise KeyError(name)


STRUCT = "gui/workflow/wf_scene_structure.py"


class RenameTest(unittest.TestCase):
    def test_buttons_and_titles(self):
        lay = _src("gui/workflow/wf_layout.py")
        self.assertIn('text="场变换"', lay)
        self.assertIn('text="场扩展"', lay)  # t465u: 场加工改名场扩展
        self.assertNotIn('text="变换",', lay)
        self.assertNotIn('text="加工",', lay)
        src = _src(STRUCT)
        self.assertIn('dlg.title("场扩展")', src)
        self.assertIn('text="场扩展", font=', src)
        self.assertNotIn("场加工", src)
        self.assertIn('dlg.title("场变换")', src)  # t465u
        self.assertNotIn('"加工"', src)
        self.assertIn('text="加工本场"', src)  # 按钮名不变


class DialogOptionsTest(unittest.TestCase):
    def test_bridge_radios_and_dispatch(self):
        src = _src(STRUCT)
        self.assertIn('text="另加一场，本场前面铺垫", value="bridge_prev"', src)
        self.assertIn('text="另加一场，本场后面延展", value="bridge_next"', src)
        self.assertIn("can_bridge = scene_has_spoken_words(scene)", src)
        self.assertEqual(src.count("state=bridge_state"), 2)
        self.assertIn("只有动作和音效、没有说话时，这两项灰掉", src)
        self.assertIn("没有说话的场不加铺垫，也不加延展", src)
        self.assertIn("originals = story[start:]", src)  # 加工本集只走点下去时已有的场
        self.assertIn("self._scene_index_of(scene_obj)", src)  # 新插入的场不在这份名单里
        self.assertNotIn("另加一场只加工这一场", src)
        self.assertIn('self._insert_bridge_scene(place == "bridge_prev", who)', src)
        self.assertNotIn("不能另加承接上一场的一场", src)
        self.assertNotIn("不能另加承接下一场的一场", src)
        order = [src.index(t) for t in ('value="after"', 'value="bridge_prev"', 'value="bridge_next"', 'value="here_prev"')]
        self.assertEqual(order, sorted(order))

    def test_insert_prompts_are_independent_between_scenes(self):
        src = _src(STRUCT)
        people = src[src.index("def _people_transition_fields"):src.index("def _scene_still_paths")]
        for bit in ("独立的新一场", "两场合在一起", "前面那场", "后面那场", "between_scene_system(False)"):
            self.assertIn(bit, people)
        narr = src[src.index("def _narrator_transition_fields"):src.index("def _people_transition_fields")]
        for bit in ("独立的新一场", "两场合在一起", "between_scene_system(True)"):
            self.assertIn(bit, narr)
        self.assertIn('state=tk.NORMAL if has_prev else tk.DISABLED', src[src.index('value="before"') - 80:src.index('value="before"') + 160])
        self.assertIn("不能插在前面", src)
        self.assertIn("不能插在后面", src)
        insert = src[src.index("def _insert_transition_scene"):src.index("def _insert_bridge_scene")]
        self.assertIn("bridge=True", insert)
        self.assertIn("merge_neighbor_actors", insert)


class BridgePromptTest(unittest.TestCase):
    def _system(self):
        ns = {"_SPEAK_FORMAT_RULE": "FMT", "_SECTION_RULE": "SEC"}
        return _func(STRUCT, "bridge_scene_system", ns)

    def test_extend_is_action_and_sound_only(self):
        f = self._system()
        prev = f(True)
        for bit in ("没有任何说话", "铺垫", "不是去接上一场", "每个动作后面紧跟一对方括号音效",
                    "caption、visual、speak_action。"):
            self.assertIn(bit, prev)
        self.assertNotIn("speak_action、line", prev)
        nxt = f(False)
        self.assertIn("延展", nxt)
        self.assertIn("不是去接下一场", nxt)


class KeepActionSoundTest(unittest.TestCase):
    def test_drops_spoken_words(self):
        src = _src(STRUCT)
        start = src.index("_ACTION_SOUND_TOKEN_RE")
        end = src.index("\ndef clean_speak_action")
        code = src[start:end]
        ns = {"re": __import__("re"), "clean_speak_action": lambda text: text or ""}
        exec(compile(code, STRUCT, "exec"), ns)
        out = ns["keep_action_and_sound"](
            "<1>(低头理了理皂靴)[衣料摩擦声]<1s>当年一介寒儒，哪样不是银子换来的？"
        )
        self.assertIn("(低头理了理皂靴)", out)
        self.assertIn("[衣料摩擦声]", out)
        self.assertIn("<1s>", out)
        self.assertNotIn("寒儒", out)


class _WF:
    def __init__(self, scenes):
        self.scenes = scenes
        self.calls = []
        self.saved = 0

    def get_scene_by_index(self, i):
        return self.scenes[i] if 0 <= i < len(self.scenes) else None

    def max_id(self, _scene):
        return max(int(s["id"]) for s in self.scenes)

    def _retarget_actor_versions(self, dup, scene):
        pass

    def copy_inserted_scene_media(self, dup, current, *, earlier=None, later=None, bridge=False):
        self.calls.append((dup, current, earlier, later, bridge))

    def save_scenes_to_json(self):
        self.saved += 1


class InsertBridgeTest(unittest.TestCase):
    def _run(self, scenes, idx, toward_prev, fields=None):
        from utility import scene_clone

        msgs, pops = [], []
        ns = {"copy": copy, "messagebox": SimpleNamespace(showinfo=lambda *a, **k: msgs.append(a[1])),
              "show_auto_close_popup": lambda *a, **k: pops.append(a[2])}
        ns["scene_has_spoken_words"] = _scene_has_spoken_words()
        fn = _func(STRUCT, "_insert_bridge_scene", ns)
        wf = _WF(scenes)
        enhanced = []
        me = SimpleNamespace(
            workflow=wf, current_scene_index=idx, root=None, update_current_scene=lambda: None,
            refresh_gui_scenes=lambda: None,
            _enhance_bridge_images=lambda d: enhanced.append(d),  # t467u: 插入后增强首尾图
            enhanced=enhanced,
            _bridge_scene_fields=lambda sc, tp: dict(fields) if fields is not None else
            {"caption": "铺垫", "speak_action": "<1>(走过来)[脚步声]"},
        )
        fn(me, toward_prev, "people")
        return wf, me, msgs, pops, scene_clone

    def _scenes(self):
        return [
            {"id": 1, "speak_action": "<1>上一场。", "clip_image": "a.webp", "clip_image_last": "a_last.webp"},
            {"id": 2, "speak_action": "<1>这一场。", "clip_image": "b.webp", "clip_image_last": "b_last.webp",
             "clip": "b.mp4", "clip_audio": "b.wav", "speaking_timing": {"x": 1}, "video_action_clip": True},
            {"id": 3, "speak_action": "<1>下一场。", "clip_image": "c.webp"},
        ]

    def test_bridge_prev_inserted_before_with_neighbor_frames(self):
        scenes = self._scenes()
        cur = scenes[1]
        wf, me, msgs, pops, sc = self._run(scenes, 1, True)
        self.assertEqual(msgs, [])
        self.assertEqual(len(scenes), 4)
        dup = scenes[1]
        self.assertIs(scenes[2], cur)
        self.assertEqual(me.current_scene_index, 1)
        self.assertEqual(dup["id"], 4)
        self.assertEqual(dup[sc.BRIDGE_KEY], "prev")
        self.assertTrue(sc.is_bridge_scene(dup))
        self.assertEqual(dup["speak_action"], "<1>(走过来)[脚步声]")
        self.assertEqual(dup["transition"]["延伸"], "铺垫")
        for key in ("speaking_timing", "video_action_clip"):
            self.assertNotIn(key, dup)
        (d, current, earlier, later, bridge), = wf.calls
        self.assertIs(d, dup)
        self.assertIs(earlier, None)
        self.assertIs(later, None)
        self.assertTrue(bridge)
        self.assertNotIn("clip", current)
        self.assertNotIn("clip_audio", current)
        self.assertEqual(current["clip_image"], "b.webp")
        self.assertEqual(wf.saved, 1)
        self.assertEqual(len(me.enhanced), 1)  # t467u
        self.assertIs(me.enhanced[0], dup)
        self.assertEqual(len(pops), 1)

    def test_bridge_next_inserted_after(self):
        scenes = self._scenes()
        cur = scenes[1]
        wf, me, msgs, _p, sc = self._run(scenes, 1, False)
        self.assertIs(scenes[1], cur)
        self.assertEqual(scenes[2][sc.BRIDGE_KEY], "next")
        self.assertEqual(me.current_scene_index, 2)
        (_d, _c, earlier, later, bridge), = wf.calls
        self.assertIs(earlier, None)
        self.assertIs(later, None)
        self.assertTrue(bridge)
        self.assertEqual(scenes[2]["transition"]["延伸"], "延展")

    def test_first_and_last_scene_still_extend(self):
        scenes = self._scenes()
        wf, _me, msgs, _p, _sc = self._run(scenes, 0, True)
        self.assertEqual(msgs, [])
        self.assertEqual(len(scenes), 4)
        self.assertEqual(wf.calls[0][2], None)
        scenes = self._scenes()
        wf, _me, msgs, _p, sc = self._run(scenes, 2, False)
        self.assertEqual(msgs, [])
        self.assertEqual(len(scenes), 4)
        self.assertEqual(scenes[3][sc.BRIDGE_KEY], "next")

    def test_action_only_scene_is_not_extended(self):
        scenes = [{"id": 1, "speak_action": "<1>(低头理了理皂靴)[衣料摩擦声]"}]
        wf, _me, msgs, pops, _sc = self._run(scenes, 0, True)
        self.assertEqual(len(scenes), 1)
        self.assertEqual(wf.calls, [])
        self.assertEqual(wf.saved, 0)
        self.assertEqual(pops, [])
        self.assertTrue(msgs)
        self.assertIn("没有说出来的话", msgs[0])


def _scene_has_spoken_words():
    import config_prompt
    import re

    mark = re.compile(r"[<＜]\s*\d+(?:\.\d+)?\s*s?\s*[>＞]")
    ns = {"config_prompt": config_prompt, "re": re, "_SPEAK_MARK_RE": mark}
    _func(STRUCT, "spoken_flat", ns)
    return _func(STRUCT, "scene_has_spoken_words", ns)


class SpokenGateTest(unittest.TestCase):
    def test_speech_allows_action_and_sound_does_not(self):
        has = _scene_has_spoken_words()
        self.assertTrue(has({"speak_action": "<1>(点头)这事不能再拖了。"}))
        self.assertTrue(has({"speak_action": "<1>(低头)[衣料声]<1>当年一介寒儒。"}))
        self.assertFalse(has({"speak_action": "<1>(低头理了理皂靴)[衣料摩擦声]"}))
        self.assertFalse(has({"speak_action": "<1>(望向门外)[一小段丝竹]"}))
        self.assertFalse(has({"speak_action": ""}))
        self.assertFalse(has({}))
        self.assertFalse(has(None))


class BridgeMediaCopyTest(unittest.TestCase):
    """magic_workflow.copy_inserted_scene_media(bridge=True)：起始图 = 起点那场的尾图，尾图 = 终点那场的起始图，另存新文件。"""

    def _copy_fn(self):
        import utility.scene_image_slots  # noqa: F401

        stored = []

        def refresh(dup, key, ext, src, *_a):
            dup[key] = f"NEW[{key}]<-{os.path.basename(src)}"
            stored.append((key, os.path.basename(src)))

        ns = {"os": os, "refresh_scene_media": refresh}
        fake = SimpleNamespace()
        for name in ("copy_inserted_scene_media", "_copy_media_slot", "_existing_media_path"):
            _func("magic_workflow.py", name, ns)
        mw = _src("magic_workflow.py")
        fake._INSERTED_MEDIA_KEYS = (("clip", ".mp4"), ("clip_audio", ".wav"), ("narration", ".mp4"),
                                     ("narration_audio", ".wav"), ("zero", ".mp4"), ("zero_audio", ".wav"))
        self.assertIn('("zero_audio", ".wav"),', mw)
        fake._SCENE_PICTURE_KEYS = ()
        fake._existing_media_path = ns["_existing_media_path"]
        fake._copy_media_slot = lambda dup, key, src, ext: ns["_copy_media_slot"](fake, dup, key, src, ext)
        fake.write_scene_page_png = lambda *a, **k: None
        fake._attach_new_episode_page = lambda *a, **k: None
        return (lambda *a, **k: ns["copy_inserted_scene_media"](fake, *a, **k)), stored

    def test_prev_bridge_frames(self):
        from utility.scene_clone import bridge_media_source

        copy_fn, stored = self._copy_fn()
        with tempfile.TemporaryDirectory() as td:
            def f(name):
                p = os.path.join(td, name)
                Path(p).write_bytes(b"x")
                return p

            prev = {"id": 1, "clip_image": f("p.webp"), "clip_image_last": f("p_last.webp")}
            cur = {"id": 2, "clip_image": f("c.webp"), "clip_image_last": f("c_last.webp"),
                   "clip": f("c.mp4"), "clip_audio": f("c.wav")}
            nxt = {"id": 3, "clip_image": f("n.webp")}
            dup = copy.deepcopy(cur)
            copy_fn(dup, bridge_media_source(cur), earlier=prev, later=cur, bridge=True)
            self.assertEqual(dup["clip_image"], "NEW[clip_image]<-p_last.webp")
            self.assertEqual(dup["clip_image_last"], "NEW[clip_image_last]<-c.webp")
            self.assertNotIn("clip", dup)
            self.assertNotIn("clip_audio", dup)
            dup2 = copy.deepcopy(cur)
            copy_fn(dup2, bridge_media_source(cur), earlier=cur, later=nxt, bridge=True)
            self.assertEqual(dup2["clip_image"], "NEW[clip_image]<-c_last.webp")
            self.assertEqual(dup2["clip_image_last"], "NEW[clip_image_last]<-n.webp")
            # 起点那场没有尾图：用它的起始图
            del prev["clip_image_last"]
            dup3 = copy.deepcopy(cur)
            copy_fn(dup3, bridge_media_source(cur), earlier=prev, later=cur, bridge=True)
            self.assertEqual(dup3["clip_image"], "NEW[clip_image]<-p.webp")


class VideoWiringTest(unittest.TestCase):
    def test_dialog_preselects_first_and_last_frame(self):
        dlg = _src("gui/video_prompt_dialog.py")
        self.assertIn('_saved_first, _saved_last = "current:clip_image", "current:clip_image_last"', dlg)
        self.assertIn("_is_bridge(_scs0[0])", dlg)
        self.assertIn('_last_token = "current:clip_image_last"', dlg)
        self.assertIn('frames = "two" if _last_path else', dlg)
        self.assertIn("if frames == \"two\" and end:\n                    images.append(end)", dlg)


class ActionOnlySfxTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()

    ACTOR = "人物1: man/middle/chinese/甄士隐\n人物2: woman/middle/chinese/封氏"

    def test_h3_action_only_allows_sfx(self):
        import config_prompt as cp

        for sp in ("<1>(放下撥浪鼓)", "<1>(放下撥浪鼓)\n<2>(轉身退入內院)"):
            sc = {"id": 5, "visual": "院门口。", "speak_action": sp, "actor": self.ACTOR}
            p = cp.build_h3_prompt([sc], language="zh", audio_mode="none", use_visual=True, use_speaking=True,
                                   seconds=124 / 24, speech_speed=1.0)
            sound = p.split("overall_soundscape:", 1)[1].split("non_diegetic_music:", 1)[0]
            self.assertIn(cp.ACTION_ONLY_SFX_RULE, sound)
            self.assertIn("Add sound effects as the scene needs", sound)
        sc = {"id": 6, "visual": "院门口。", "speak_action": "<1>老爷请留步。", "actor": self.ACTOR}
        p = cp.build_h3_prompt([sc], language="zh", audio_mode="none", use_visual=True, use_speaking=True,
                               seconds=124 / 24, speech_speed=1.0)
        self.assertNotIn(cp.ACTION_ONLY_SFX_PREFIX, p)

    def test_flow_prompt_action_only_allows_sfx(self):
        import config_prompt as cp

        kw = dict(frames="one", background="none", evolve="keep", visual_style="写实 (Realistic)",
                  use_visual=True, use_speaking=True)
        act = {"id": 5, "visual": "院门口。", "speak_action": "<1>(放下撥浪鼓)\n<2>(拱手)", "actor": self.ACTOR}
        p = cp.build_video_flow_prompt(scene_content=[act], **kw)
        self.assertIn(cp.ACTION_ONLY_SFX_SOUND_LINE, p)
        self.assertNotIn("Sound: natural sound of the place only.", p)
        talk = dict(act, speak_action="<1>老爷请留步。")
        p = cp.build_video_flow_prompt(scene_content=[talk], **kw)
        self.assertNotIn(cp.ACTION_ONLY_SFX_PREFIX, p)
        self.assertIn("Sound: natural sound of the place only.", p)
        p = cp.build_video_flow_prompt(scene_content=[act], speaking_as_story=True, **kw)
        self.assertNotIn(cp.ACTION_ONLY_SFX_PREFIX, p)  # 讲话当故事内容：照旧用 Sound effects only 那条

    def test_helper(self):
        import config_prompt as cp

        self.assertTrue(cp.scenes_are_action_only([{"speak_action": "<1>(走)"}, {"speak_action": "<2>(坐)"}]))
        self.assertFalse(cp.scenes_are_action_only([{"speak_action": "<1>(走)"}, {"speak_action": "<2>好。"}]))
        self.assertFalse(cp.scenes_are_action_only([{"speak_action": ""}]))
        self.assertFalse(cp.scenes_are_action_only([]))


if __name__ == "__main__":
    unittest.main()
