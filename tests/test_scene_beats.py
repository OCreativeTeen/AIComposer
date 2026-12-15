"""找帧：讲话 → 落脚点和三个发展点，再写成四张图的提示词。"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utility.scene_beats import (  # noqa: E402
    DEVELOP_PERFORM,
    START_FRAME1,
    START_FRAME2,
    START_LAST,
    beat_image_prompt,
    beat_kept_slots,
    beat_ref_roles,
    beat_steps_from,
    beat_system,
    beat_user,
    episode_start,
    parse_scene_beats,
)


class SceneBeatsTest(unittest.TestCase):
    def test_parse_four_beats(self):
        raw = (
            '{"landing": "The two stay seated as the room goes quiet.", '
            '"turn1": "He leans in.", "turn2": "She looks away.", "turn3": "They both look out."}'
        )
        beats = parse_scene_beats(raw)
        self.assertEqual(list(beats), ["landing", "turn1", "turn2", "turn3"])
        self.assertIn("quiet", beats["landing"])

    def test_parse_rejects_a_missing_turn(self):
        with self.assertRaises(ValueError):
            parse_scene_beats('{"landing": "End.", "turn1": "Mid.", "turn2": "Later."}')

    def test_speak_stays_and_perform_may_cut(self):
        user = beat_user("<1> 洪水来了。 <2> 我们得走。")
        self.assertIn("洪水来了", user)
        speak = beat_system("speak")
        self.assertIn("No scene change", speak)
        self.assertIn("interview", speak)
        perform = beat_system(DEVELOP_PERFORM)
        self.assertIn("actors", perform)
        self.assertIn("scene change", perform)
        self.assertIn("cross into the story", perform)
        self.assertIn("outdoors stays outdoors", perform)
        self.assertIn("Do not write them sitting in a room", perform)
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
        zero = beat_image_prompt("turn3", "The tower leans.", two_frames=True, develop="speak", camera="wide")
        self.assertIn("latest", zero)
        self.assertIn("wide view", zero)
        self.assertIn("Do not cut", zero)
        self.assertIn("Do not replace a protagonist", zero)
        self.assertNotIn("portrait of", zero)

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
        self.assertEqual(beat_ref_roles("turn3"), ["start", "frame1", "frame2", "landing"])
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
            "turn3", "The tower leans.", develop="speak", refs=beat_ref_roles("turn3"),
            portraits=[{"label": "林芳", "image_no": 5}],
        )
        self.assertIn("Image 3 is the middle step", last)
        self.assertIn("Image 4 is where this scene lands", last)
        self.assertIn("closest to the landing", last)
        self.assertIn("Image 5 is the portrait of 林芳", last)
        wide = beat_image_prompt(
            "landing", "They stay.", develop="speak",
            aspect="OUTPUT FORMAT: 16:9 landscape (1920x1080). The output image MUST be 16:9 landscape (wider than tall).",
        )
        self.assertTrue(wide.startswith("OUTPUT FORMAT: 16:9 landscape (1920x1080)"))
        self.assertIn("MUST be 16:9", wide)

    def test_start_keeps_earlier_frames_and_episode_stops_at_the_landing(self):
        self.assertEqual([step[0] for step in beat_steps_from("clip")], ["landing", "turn1", "turn2", "turn3"])
        self.assertEqual([step[0] for step in beat_steps_from(START_LAST)], ["turn1", "turn2", "turn3"])
        self.assertEqual([step[0] for step in beat_steps_from(START_FRAME1)], ["turn2", "turn3"])
        self.assertEqual([step[2] for step in beat_steps_from(START_FRAME2)], ["Frame 3"])
        self.assertEqual(beat_kept_slots("clip"), ())
        self.assertEqual(beat_kept_slots(START_LAST)[0][1], "clip_image_last")
        kept = [item[1] for item in beat_kept_slots(START_FRAME2)]
        self.assertEqual(kept, ["clip_image_last", "narration_image", "narration_image_last"])
        self.assertEqual(episode_start(START_FRAME1), START_LAST)
        self.assertEqual(episode_start(START_FRAME2), START_LAST)
        self.assertEqual(episode_start("clip"), "clip")
        self.assertEqual(episode_start(START_LAST), START_LAST)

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
