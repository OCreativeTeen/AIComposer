
"""t283: 自动15.1秒 / 自动10秒，RULE 0 不加人，首帧→尾帧缓慢演变，运镜只按选择。"""
import os
import unittest

import config_prompt as cp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCENE = {"id": 1, "visual": "A man sits at a desk.", "speak_action": "<1> Hello there.",
         "actor": "1 man/mature/chinese/Li"}
MOVE_WORDS = ("may pan", "may turn", "may move slowly", "may drift", "摄像机可以")


def h3(camera="none", frames="one", cut="still"):
    p = cp.build_h3_prompt([dict(SCENE)], frames=frames, camera=camera, cut=cut, seconds=10)
    return cp.ensure_video_no_subtitle_first_line(p, cut=cut, two_frames=(frames == "two"))


def flow(camera="none", frames="one", cut="still"):
    return cp.build_video_flow_prompt(frames=frames, background="none", evolve="keep", visual_style="realistic",
                                      scene_content=[dict(SCENE)], camera=camera, cut=cut,
                                      use_speaking=True, use_actor=True)


def fyi(camera="none", frames="one", cut="still"):
    return cp.build_video_fyi_only_prompt(frames=frames, evolve="keep", visual_style="realistic",
                                          camera=camera, cut=cut, fyi="wind")


class AutoLengthTest(unittest.TestCase):
    LONG = "hello world " * 60

    def test_auto_15_default_unchanged_on_tela(self):
        pick, *_ = cp.auto_minimax_dynamic_choice(self.LONG, tela=True)
        self.assertAlmostEqual(float(pick.rstrip("s")), 362 / 24, places=4)
        pick2, *_ = cp.auto_minimax_dynamic_choice(self.LONG, tela=True, max_seconds=None)
        self.assertEqual(pick, pick2)

    def test_auto_10_caps_at_243_frames(self):
        pick, speed, *_ = cp.auto_minimax_dynamic_choice(self.LONG, tela=True, max_seconds=243 / 24)
        self.assertAlmostEqual(float(pick.rstrip("s")), 243 / 24, places=4)
        self.assertLess(speed, 1.0)

    def test_auto_10_short_speech_same_as_auto(self):
        a = cp.auto_minimax_dynamic_choice("<1> Hi.", tela=True)
        b = cp.auto_minimax_dynamic_choice("<1> Hi.", tela=True, max_seconds=243 / 24)
        self.assertEqual(a[0], b[0])

    def test_dialog_has_two_auto_options_and_legacy_auto(self):
        src = open(os.path.join(ROOT, "gui", "video_prompt_dialog.py"), encoding="utf-8").read()
        self.assertIn('text="自动", value="auto"', src)
        self.assertIn('text="自动10秒", value="auto10"', src)
        self.assertIn('saved_duration in ("自动", "auto15", "自动15.1秒")', src)
        self.assertIn('"auto", "auto10") else "auto"', src)
        self.assertIn('_auto10 = _dur == "auto10"', src)
        self.assertIn("AUTO10_MAX_SECONDS = 243 / 24", src)


class NoNewCharactersTest(unittest.TestCase):
    def test_rule_0_is_first_and_before_subtitles(self):
        for cut in ("still", "time", "once", "once_time"):
            line = cp.video_first_line(cut)
            self.assertTrue(line.startswith("RULE 0 — NO NEW CHARACTERS (THE STRONGEST RULE"), cut)
            self.assertLess(line.index("RULE 0"), line.index("RULE 1"))
            self.assertLess(line.index("RULE 1"), line.index("RULE 2 — NO SUBTITLES"))

    def test_rule_0_in_prompts(self):
        self.assertIn("RULE 0 — NO NEW CHARACTERS", h3())
        self.assertIn("RULE 0 — NO NEW CHARACTERS", fyi())

    def test_old_first_line_is_replaced(self):
        import importlib.util as u
        s = u.spec_from_file_location("old_cp_t283", os.path.join(ROOT, "_bak_t283", "config_prompt.py"))
        if not os.path.exists(os.path.join(ROOT, "_bak_t283", "config_prompt.py")):
            self.skipTest("no backup")
        m = u.module_from_spec(s)
        s.loader.exec_module(m)
        old = m.video_first_line("still")
        out = cp.ensure_video_no_subtitle_first_line(old + "\n\nbody", cut="still")
        self.assertNotIn("The camera may pan", out)
        self.assertEqual(out.count("RULE 2 — NO SUBTITLES"), 1)
        self.assertTrue(out.startswith("RULE 0"))


class TwoFrameEvolutionTest(unittest.TestCase):
    def test_first_only_no_transition_stays_no_transition(self):
        line = cp.video_first_line_for("still", "keep", False)
        self.assertIn("RULE 1 — ONE CONTINUOUS SHOT", line)
        self.assertNotIn("FIRST-TO-LAST", line)
        self.assertIn("Transition: none. One continuous shot", h3(frames="one"))

    def test_first_and_last_ignore_no_transition(self):
        for cut in ("still", "time"):
            line = cp.video_first_line_for(cut, "keep", True)
            self.assertIn("FIRST-TO-LAST FRAME EVOLUTION", line)
            self.assertIn("only the background and the place change gradually", line)
            self.assertIn("about 1.5 times normal speed", line)
            self.assertNotIn("very slowly", line)
            self.assertIn("No sudden jump", line)
            self.assertIn("No transition", line)
            self.assertIn("The dialog chose no transition", line)
            self.assertNotIn("no-transition does not apply", line)
            self.assertIn("come back gradually and exactly to <Picture 2>", line)
            self.assertIn("In the last 1 second", line)
            self.assertIn("KEEP THE PERSON AND THE SHOT SIZE", line)
            self.assertIn("Leave <Picture 1> gradually", line)
            self.assertNotIn("transition back so the ending matches the last frame", line)
            self.assertTrue(cp.is_video_first_line(line))
            p = h3(frames="two", cut=cut)
            self.assertIn("FIRST-TO-LAST FRAME EVOLUTION", p.split("\n", 1)[0])
            self.assertIn("Only the background and the place change gradually", p)
            self.assertIn("about 1.5 times normal speed", p)

    def test_once_transition_with_two_frames_returns_to_the_last_frame(self):
        line = cp.video_first_line_for("once", "keep", True)
        self.assertIn("exactly one transition", line)
        self.assertIn("RETURN TO THE LAST FRAME", line)
        self.assertIn("goes to the scene and the situation that help the ending match the last frame", line)
        self.assertNotIn("The dialog chose no transition", line)
        self.assertNotIn("do not use a transition", line)
        self.assertNotEqual(line, cp.video_first_line("once"))

    def test_send_side_keeps_two_frame_line(self):
        p = h3(frames="two")
        again = cp.ensure_video_no_subtitle_first_line(p)  # 发送端不给 cut：保留原来那一种
        self.assertEqual(again.split("\n", 1)[0], p.split("\n", 1)[0])
        self.assertIn("FIRST-TO-LAST", again.split("\n", 1)[0])
        locked = h3(frames="two")
        self.assertIn("The last frame matches <Picture 2>", locked)
        self.assertIn("Do not reach <Picture 2> early and then hold still.", locked)
        self.assertNotIn("already partway to <Picture 2>", locked)


class CameraTest(unittest.TestCase):
    def test_default_camera_is_locked_everywhere(self):
        for name, p in (("h3", h3()), ("flow", flow()), ("fyi", fyi()),
                        ("h3 two", h3(frames="two")), ("flow two", flow(frames="two"))):
            self.assertIn("locked and static", p, name)
            for w in MOVE_WORDS:
                self.assertNotIn(w, p, f"{name}: {w}")
            for w in ("orbit", "rotate"):
                # locked line names them only to forbid them
                for sent in p.replace("\n", " ").split(". "):
                    if w in sent.lower():
                        self.assertIn("no " + w, sent.lower(), f"{name}: {sent[:120]}")

    def test_rotation_option_uses_old_rotation_wording(self):
        for p in (h3(camera="arc"), flow(camera="arc"), fyi(camera="arc")):
            self.assertIn("the camera rotates slowly around the scene", p)
            self.assertNotIn("locked and static", p)

    def test_other_options_not_locked(self):
        p = h3(camera="push")
        self.assertIn("dolly in", p)
        self.assertNotIn("locked and static", p)

    def test_style_round_trip_default_has_no_circling(self):
        t = cp.video_style_roundtrip_rule("oil painting", "none", 10)
        self.assertNotIn("circling arc, then", t)
        self.assertIn("locked and static", t)

    def test_profiles_and_segments_have_no_hardcoded_turn(self):
        for rel in ("prompt_profiles/h3.py", "prompt_profiles/blocks.py", "prompt_profiles/strata.py",
                    "utility/minimax_segments.py", "utility/prompt_polish.py"):
            src = open(os.path.join(ROOT, rel), encoding="utf-8").read()
            for w in ("camera may pan", "camera may turn", "camera may move", "The camera may move slowly"):
                self.assertNotIn(w, src, f"{rel}: {w}")


if __name__ == "__main__":
    unittest.main()
