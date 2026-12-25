"""找帧：讲话收成三节故事，再画尾帧、Frame 1、Frame 2。"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utility.scene_beats import (  # noqa: E402
    DEVELOP_CHOICES,
    DEVELOP_PERFORM,
    DEVELOP_REPORT,
    START_CLIP,
    START_FRAME1,
    START_LAST,
    beat_image_prompt,
    beat_kept_slots,
    beat_ref_roles,
    beat_steps_for,
    best_start,
    beat_steps_from,
    episode_start,
    format_marked_story,
    frame_moments,
    frame_story_prompts,
    frame_story_three_prompts,
    sections_from_speech,
    split_speech_into_three,
    parse_marked_story,
    natural_parts,
    scene_has_story,
    video_no_story_line,
)


class SceneBeatsTest(unittest.TestCase):
    def test_story_is_marked_into_three_sections(self):
        system, user = frame_story_prompts("<1> 洪水来了。 <2> 我们得走。", "speak")
        self.assertIn("洪水来了", user)
        self.assertIn("one, two, or three", system)
        self.assertIn("only when the speech cannot be split", system)
        self.assertIn("Do not mention a speaker", system)
        self.assertIn("说话者指出", system)
        self.assertIn("Do not invent a story", system)
        self.assertIn("<1>", system)
        perform, _user = frame_story_prompts("洪水来了", DEVELOP_PERFORM)
        self.assertIn("Do not mention a speaker", perform)
        self.assertNotIn("its own picture", perform)
        two = format_marked_story(["体力劳动被认为最容易被替代。", "办公室里的人被认为绝对安全。"])
        self.assertEqual(parse_marked_story(two), [
            "体力劳动被认为最容易被替代。",
            "办公室里的人被认为绝对安全。",
        ])
        self.assertNotIn("turn2", frame_moments(parse_marked_story(two)))
        marked = format_marked_story(["The water rises.", "They climb.", "They reach the roof."])
        self.assertTrue(marked.startswith("1. The water rises."))
        self.assertIn("\n2. They climb.", marked)
        self.assertIn("\n3. They reach the roof.", marked)
        self.assertEqual(parse_marked_story(marked)[0], "The water rises.")
        self.assertEqual(parse_marked_story(marked)[2], "They reach the roof.")
        self.assertEqual(parse_marked_story("The water rises."), [])
        grouped = "【第一节】 <1> 原话一 <2> 原话二\n【第二节】 <1> 原话三\n【第三节】 <1> 原话四"
        self.assertEqual(parse_marked_story(grouped), [])
        moments = frame_moments(parse_marked_story(marked))
        self.assertIn("They reach the roof.", moments["landing"])
        self.assertIn("The water rises.", moments["turn1"])
        self.assertNotIn("They climb.", moments["turn1"])
        self.assertIn("They climb.", moments["turn2"])
        self.assertIn("The water rises.", moments["turn2"])

    def test_speak_stays_and_perform_may_cut(self):
        last = beat_image_prompt("landing", "The water is at the window.", two_frames=False, develop="speak")
        self.assertIn("same place", last)
        self.assertIn("talking", last)
        self.assertNotIn("Image 2", last)
        acted = beat_image_prompt(
            "turn2", "They climb.", two_frames=True, develop="perform", camera="push",
        )
        self.assertIn("Image 2", acted)
        self.assertIn("another place", acted)
        self.assertIn("middle", acted)
        self.assertIn("closer", acted)
        self.assertIn("Do not copy Image 1's room", acted)
        self.assertIn("crossed into the story", acted)
        self.assertIn("not in the room of Image 1", acted)
        wide = beat_image_prompt("turn2", "The tower leans.", two_frames=True, develop="speak", camera="wide")
        self.assertIn("middle", wide)
        self.assertIn("Camera: fixed", wide)
        self.assertIn("Do not cut", wide)
        self.assertIn("Do not replace a protagonist", wide)
        self.assertNotIn("portrait of", wide)
        self.assertEqual([label for _key, label in DEVELOP_CHOICES], [
            "说话动作", "故事表演", "配背景 · 基本不动", "配背景 · 讲演报告", "配背景 · 城市沉思", "配背景 · 现场查看",
        ])
        report = beat_image_prompt("landing", "The point is ready.", develop=DEVELOP_REPORT)
        self.assertIn("dubbed stage moment", report)
        self.assertIn("No lip sync", report)
        self.assertIn("same stage", report)
        self.assertNotIn("story's own place", report)
        city = beat_image_prompt("turn1", "He stops.", develop="city")
        self.assertIn("alone", city)
        self.assertIn("looking up", city)
        site = beat_image_prompt("landing", "He checks the wall.", develop="site")
        self.assertIn("same site", site)
        self.assertIn("pointing", site)
        desk = beat_image_prompt("turn2", "He pauses.", develop="desk")
        self.assertIn("same site", desk)
        self.assertIn("No lip sync", desk)
        from utility.scene_beats import video_develop_line
        self.assertIn("on stage", video_develop_line("report"))
        self.assertIn("alone in the city", video_develop_line("city"))
        self.assertNotIn("speech", video_develop_line("report").lower())
        self.assertNotIn("talk", video_develop_line("speak").lower())
        still = beat_image_prompt("landing", "He stays.", develop="still", camera="push")
        self.assertIn("nearly motionless", still)
        self.assertIn("Do not wave", still)
        self.assertIn("closer than Image 1", still)
        held = beat_image_prompt("turn1", "He stays.", develop="still", camera="none")
        self.assertIn("keep the view of Image 1", held)
        self.assertIn("almost still", video_develop_line("still"))
        self.assertIn("No lip sync", video_develop_line("music"))
        self.assertIn("Mouths stay closed", video_develop_line("music"))
        self.assertIn("gradually and evenly", video_develop_line("still"))
        between = beat_image_prompt(
            "turn1", "He stays.", develop="still", refs=["start", "landing"],
        )
        self.assertIn("nearly the same person", between)
        self.assertIn("only the background differ", between)

    def test_video_prompt_follows_develop_type(self):
        import config_prompt as cp

        scene = {
            "visual": "台上",
            "speak_action": "<1> 各位，这一段要讲清楚。",
            "actor": "人物1: man/middle/american/甲",
        }
        report = cp.build_video_flow_prompt(
            frames="one", background="none", evolve="keep", visual_style="realistic",
            scene_content=[scene], use_speaking=True, use_actor=True, develop="report",
        )
        self.assertIn("Development: on stage", report)
        self.assertIn("各位，这一段要讲清楚", report)
        city = cp.build_h3_prompt(
            [scene], language="zh", use_speaking=True, use_actor=True, develop="city",
        )
        self.assertIn("Development: alone in the city", city)
        story = cp.build_video_flow_prompt(
            frames="one", background="none", evolve="keep", visual_style="realistic",
            scene_content=[dict(scene, story="The point is ready.")],
            use_speaking=False, use_actor=True, speaking_as_story=True,
        )
        self.assertIn("Development: perform the story", story)
        still = cp.build_video_flow_prompt(
            frames="one", background="none", evolve="keep", visual_style="realistic",
            scene_content=[scene], use_speaking=True, use_actor=True, develop="still", camera="pull",
        )
        self.assertIn("Development: almost still", still)
        self.assertIn("dolly out", still)
        locked = cp.build_h3_prompt(
            [scene], language="zh", use_speaking=True, use_actor=True, develop="still", camera="none",
        )
        self.assertIn("Development: almost still", locked)
        self.assertIn("locked and static", locked)
        two = cp.build_h3_prompt(
            [scene], language="zh", frames="two", seconds=8, use_speaking=False, use_actor=True,
            speaking_as_story=True, develop="still",
        )
        sealed = cp.ensure_video_no_subtitle_first_line(two, cut="still", evolve="keep", two_frames=True)
        self.assertIn("nearly motionless", sealed)
        self.assertIn("Do not wave", sealed)
        self.assertIn("only the background", sealed)
        self.assertNotIn("1.5 times", sealed)
        moving = cp.build_h3_prompt(
            [scene], language="zh", frames="two", seconds=8, use_speaking=False, use_actor=True,
            speaking_as_story=True, develop="perform",
        )
        moving = cp.ensure_video_no_subtitle_first_line(moving, cut="still", evolve="keep", two_frames=True)
        self.assertIn("1.5 times", moving)

    def test_talk_prompt_lets_hands_feet_and_body_follow_the_voice(self):
        import config_prompt as cp

        scene = {
            "visual": "台上",
            "speak_action": "<1> 各位，这一段要讲清楚。",
            "actor": "人物1: man/middle/american/甲",
        }
        talk = cp.build_h3_prompt(
            [scene], language="zh", frames="two", seconds=8, use_speaking=True, use_actor=True,
            audio_mode="talk", develop="speak",
        )
        self.assertIn("matching the first frame", talk)
        self.assertIn("matching the last frame", talk)
        self.assertIn("hands may move", talk)
        self.assertIn("feet may slowly walk", talk)
        self.assertIn("body may move", talk)
        self.assertIn("rise and fall of the speech or song", talk)
        self.assertIn("The face stays visible for the whole clip.", talk)
        self.assertIn("Do not crop the head.", talk)
        self.assertIn("KEEP THE PERSON AND THE SHOT SIZE", talk)
        self.assertIn("The whole head stays inside the picture for every second", talk)
        self.assertNotIn("Only small reactions change", talk)
        self.assertNotIn("stays where they are in <Picture 1>", talk)
        still = cp.build_h3_prompt(
            [scene], language="zh", frames="two", seconds=8, use_speaking=False, use_actor=True,
            audio_mode="music", develop="still",
        )
        self.assertIn("nearly motionless", still)
        self.assertIn("Do not wave", still)
        self.assertNotIn("feet may slowly walk", still)
        guard = cp.video_guard_block([scene], audio_mode="talk")
        self.assertIn("feet may slowly walk", guard)
        self.assertIn("hands may move", guard)

    def test_no_story_uses_the_develop_type(self):
        self.assertFalse(scene_has_story({"visual": "台上"}))
        self.assertTrue(scene_has_story({"speak_action": "<1> 各位。"}))
        parts = natural_parts("city")
        self.assertEqual(len(parts), 3)
        self.assertIn("looks up", parts[2])
        still = natural_parts("still")
        self.assertIn("nearly motionless", still[0])
        self.assertIn("background has arrived", still[2])
        prompt = beat_image_prompt("turn1", parts[0], develop="city", refs=["start", "landing"])
        self.assertIn("looking up", prompt)
        self.assertIn("alone", prompt)
        import config_prompt as cp

        scene = {"visual": "城边", "actor": "人物1: man/middle/american/甲"}
        text = cp.build_video_flow_prompt(
            frames="two", background="none", evolve="keep", visual_style="realistic",
            scene_content=[scene], use_visual=True, use_speaking=False, use_actor=True, develop="city",
        )
        self.assertIn("No story text is given", text)
        self.assertIn("looking up", text)
        held = cp.build_h3_prompt(
            [scene], language="zh", use_visual=True, use_speaking=False, use_actor=True, develop="still",
        )
        self.assertIn("No story text is given", held)
        self.assertIn("nearly motionless", held)
        self.assertIn("Do not wave", held)
        self.assertNotIn("a gesture", held)

    def test_portraits_confirm_or_replace_and_keep_clothes(self):
        landing = beat_image_prompt(
            "landing", "They stay seated.", two_frames=False, develop="speak",
            portraits=[{"label": "林芳", "image_no": 2}],
        )
        self.assertIn("Image 2 is the portrait of 林芳", landing)
        self.assertIn("confirm that face", landing)
        self.assertIn("replace that protagonist", landing)
        self.assertIn("Do not change their clothes", landing)
        self.assertNotIn("Image 2 is where this scene lands", landing)
        turn = beat_image_prompt(
            "turn1", "He leans in.", two_frames=True, develop="perform",
            portraits=[{"label": "林芳", "image_no": 3}, {"label": "王磊", "image_no": 4}],
        )
        self.assertIn("Image 2 is where this scene lands", turn)
        self.assertIn("Image 3 is the portrait of 林芳", turn)
        self.assertIn("Image 4 is the portrait of 王磊", turn)
        self.assertIn("Do not turn a protagonist into someone else", turn)
        self.assertIn("Do not change their appearance", turn)

    def test_each_frame_carries_the_steps_already_drawn(self):
        self.assertEqual(beat_ref_roles("landing"), ["start"])
        self.assertEqual(beat_ref_roles("turn1"), ["start", "landing"])
        self.assertEqual(beat_ref_roles("turn2"), ["start", "frame1", "landing"])
        first = beat_image_prompt(
            "turn1", "He leans in.", develop="speak", refs=beat_ref_roles("turn1"),
        )
        self.assertIn("Image 1 is the start of this scene", first)
        self.assertIn("Image 2 is where this scene lands", first)
        self.assertIn("closest to the start", first)
        middle = beat_image_prompt(
            "turn2", "She looks away.", develop="perform", refs=beat_ref_roles("turn2"),
        )
        self.assertIn("Image 2 is the first step", middle)
        self.assertIn("Image 3 is where this scene lands", middle)
        self.assertIn("middle step", middle)
        last = beat_image_prompt(
            "turn2", "The tower leans.", develop="speak", refs=beat_ref_roles("turn2"),
            portraits=[{"label": "林芳", "image_no": 4}],
        )
        self.assertIn("Image 2 is the first step", last)
        self.assertIn("Image 3 is where this scene lands", last)
        self.assertIn("Image 4 is the portrait of 林芳", last)
        wide = beat_image_prompt(
            "landing", "They stay.", develop="speak",
            aspect="OUTPUT FORMAT: 16:9 landscape (1920x1080). The output image MUST be 16:9 landscape (wider than tall).",
        )
        self.assertTrue(wide.startswith("OUTPUT FORMAT: 16:9 landscape (1920x1080)"))
        self.assertIn("MUST be 16:9", wide)

    def test_start_keeps_earlier_frames_and_episode_stops_at_the_landing(self):
        self.assertEqual([step[0] for step in beat_steps_from("clip")], ["landing", "turn1", "turn2"])
        self.assertEqual([step[0] for step in beat_steps_from(START_LAST)], ["turn1", "turn2"])
        self.assertEqual([step[2] for step in beat_steps_from(START_FRAME1)], ["Frame 2"])
        self.assertEqual(beat_kept_slots("clip"), ())
        self.assertEqual(beat_kept_slots(START_LAST)[0][1], "clip_image_last")
        kept = [item[1] for item in beat_kept_slots(START_FRAME1)]
        self.assertEqual(kept, ["clip_image_last", "narration_image"])
        self.assertEqual(episode_start(START_FRAME1), START_FRAME1)
        self.assertEqual(episode_start("frame2"), "clip")
        self.assertEqual(episode_start("clip"), "clip")
        self.assertEqual(episode_start(START_LAST), START_LAST)
        self.assertEqual(best_start(START_CLIP, 1), START_CLIP)
        self.assertEqual(best_start(START_LAST, 1), START_CLIP)
        self.assertEqual(best_start(START_LAST, 2), START_LAST)
        self.assertEqual(best_start(START_FRAME1, 3), START_FRAME1)
        self.assertEqual(best_start(START_FRAME1, 2), START_LAST)
        self.assertEqual(best_start(START_FRAME1, 1), START_CLIP)
        self.assertEqual([step[2] for step in beat_steps_for(best_start(START_LAST, 1), 1)], ["Clip Last"])
        self.assertEqual([step[2] for step in beat_steps_for(best_start(START_FRAME1, 2), 2)], ["Frame 1"])
        self.assertEqual([step[2] for step in beat_steps_for(best_start(START_FRAME1, 3), 3)], ["Frame 2"])
        from utility.scene_beats import start_choices
        self.assertEqual([key for key, _label in start_choices(1)], ["clip"])
        self.assertIn("尾帧", start_choices(1)[0][1])
        self.assertEqual([key for key, _label in start_choices(2)], ["clip", "last"])
        self.assertEqual([key for key, _label in start_choices(3)], ["clip", "last", "frame1"])
        self.assertEqual([step[2] for step in beat_steps_for("clip", 1)], ["Clip Last"])
        self.assertEqual([step[2] for step in beat_steps_for("clip", 2)], ["Clip Last", "Frame 1"])
        self.assertEqual([step[2] for step in beat_steps_for("clip", 3)], ["Clip Last", "Frame 1", "Frame 2"])
        from utility.scene_beats import frame_section_count
        self.assertEqual(frame_section_count("perform", 2), 2)
        self.assertEqual(frame_section_count("perform", 3), 3)
        self.assertEqual(frame_section_count("perform", 1), 3)
        self.assertEqual(frame_section_count("still", 2), 3)
        self.assertEqual(frame_section_count("speak", 3), 3)
        self.assertEqual(beat_steps_for(START_FRAME1, 2), ())
        one = format_marked_story(["这几年对 AI 的预测错了。"])
        self.assertEqual(parse_marked_story(one), ["这几年对 AI 的预测错了。"])

    def test_a_speech_that_will_not_split_becomes_three_sections(self):
        system, _user = frame_story_three_prompts("<1> 甲。 <2> 乙。", DEVELOP_PERFORM)
        self.assertIn("exactly three", system)
        self.assertIn("one complete meaning", system)
        speech = "<1> 越盘算越无力。 <2> 加勒没有低头去量自己的存量。 <1> 他仰望更高的源头，走进泥泞。 <2> 踏进泥泞的人反而越走越有力量。"
        calls = []

        def ask(system, user):
            calls.append(system[:24])
            return "没有编号"

        parts = sections_from_speech(speech, DEVELOP_PERFORM, ask)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(parts), 3)
        self.assertNotIn("<", " ".join(parts))
        cut = split_speech_into_three(speech)
        self.assertEqual(len(cut), 3)
        self.assertNotIn("<1>", " ".join(cut))

        def once(system, user):
            return "1. 只有这一句说得清。"

        self.assertEqual(sections_from_speech(speech, DEVELOP_PERFORM, once), ["只有这一句说得清。"])

        def second_is_one(system, user):
            if "one complete meaning" in system:
                return "1. 整段是一个意思。"
            return "没有编号"

        self.assertEqual(sections_from_speech(speech, DEVELOP_PERFORM, second_is_one), ["整段是一个意思。"])
        whole = sections_from_speech("越盘算越无力。", DEVELOP_PERFORM, ask)
        self.assertEqual(whole, ["越盘算越无力。"])

    def test_portrait_images_follow_the_scene_stills(self):
        from gui.workflow.wf_prompt_flows import PromptFlowsMixin

        people = [
            {"name": "女/中年/中国人/林芳", "image": "a.webp", "role": "person"},
            {"name": "男/中年/中国人/王磊", "image": "b.webp", "role": "person"},
            {"name": "女/青年/中国人/周宁", "image": "c.webp", "role": "person"},
        ]
        paths, numbered = PromptFlowsMixin._number_beat_portraits(None, people, 1, "grok")
        self.assertEqual(paths, ["a.webp", "b.webp", "c.webp"])
        self.assertEqual([row["image_no"] for row in numbered], [2, 3, 4])
        paths, numbered = PromptFlowsMixin._number_beat_portraits(None, people, 2, "qn")
        self.assertEqual(paths, ["a.webp"])
        self.assertEqual(numbered[0]["image_no"], 3)
        self.assertIn("林芳", numbered[0]["label"])


if __name__ == "__main__":
    unittest.main()
