"""故事人物栏和预览窗可以加新人物，并写进每一场 actor 的最后。"""
import unittest

from gui.dl.story_actor_panel import append_actor_to_scene


class StoryCastAddTest(unittest.TestCase):
    def test_new_person_goes_to_the_end(self):
        before = "H man/mature/chinese/藍爸爸 | woman/mature/chinese/母親"
        after = append_actor_to_scene(before, "man/youth/chinese/孩子")
        self.assertEqual(
            after,
            "H man/mature/chinese/藍爸爸 | woman/mature/chinese/母親 | man/youth/chinese/孩子",
        )

    def test_existing_person_is_not_added_twice(self):
        before = "woman/mature/chinese/母親 | man/youth/chinese/孩子"
        self.assertEqual(append_actor_to_scene(before, "man/youth/chinese/孩子"), before)

    def test_new_host_goes_in_front(self):
        after = append_actor_to_scene("woman/mature/chinese/母親", "man/mature/chinese/藍爸爸", host=True)
        self.assertTrue(after.startswith("H man/mature/chinese/藍爸爸"))
        self.assertTrue(after.endswith("woman/mature/chinese/母親"))

    def test_preview_dialog_has_add_button(self):
        from pathlib import Path

        source = Path(__file__).resolve().parents[1].joinpath("gui", "dl", "story_actor_panel.py").read_text(encoding="utf-8")
        dialog = source[source.index("class ActorEditDialog"):]
        self.assertIn('text="增加人物"', dialog)
        self.assertIn("def _add_person", dialog)


if __name__ == "__main__":
    unittest.main()
