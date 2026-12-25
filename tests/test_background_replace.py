"""背景处理：找出 Clip Last 或 Zero 帧，并写给 Grok / Gemini 的固定说明。"""
import os
import tempfile
import unittest

from PIL import Image

from utility.background_replace import (
    background_edit_images,
    background_edit_prompt,
    background_source_path,
)


def _solid(path, color, size=(8, 6)):
    Image.new("RGB", size, color).save(path)


class BackgroundReplaceTest(unittest.TestCase):
    def test_prompt_keeps_the_flag_pattern(self):
        text = background_edit_prompt("Output a 16:9 image.")
        self.assertTrue(text.startswith("Output a 16:9 image."))
        self.assertIn("Picture 1 is the current scene image", text)
        self.assertIn("Picture 2 is the background reference", text)
        self.assertIn("Keep the original pattern of any flag", text)
        self.assertIn("do not copy that person", text)

    def test_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            last = os.path.join(folder, "last.png")
            zero = os.path.join(folder, "zero.mp4")
            first = os.path.join(folder, "first.png")
            end = os.path.join(folder, "end.png")
            _solid(last, (1, 2, 3))
            _solid(first, (4, 5, 6))
            _solid(end, (7, 8, 9))
            with open(zero, "wb") as fh:
                fh.write(b"video")
            scene = {"clip_image_last": last, "zero": zero}
            self.assertEqual(background_source_path(scene, "clip_last"), os.path.abspath(last))

            def extract(video, is_first):
                self.assertEqual(os.path.abspath(video), os.path.abspath(zero))
                return first if is_first else end

            cache = {}
            self.assertEqual(
                background_source_path(scene, "zero_first", extract_frame=extract, cache=cache),
                os.path.abspath(first),
            )
            self.assertEqual(
                background_source_path(scene, "zero_last", extract_frame=extract, cache=cache),
                os.path.abspath(end),
            )

    def test_edit_images_are_clip_then_background(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = os.path.join(folder, "clip.png")
            last = os.path.join(folder, "last.png")
            _solid(clip, (255, 0, 0))
            _solid(last, (0, 255, 0))
            scene = {"clip_image": clip, "clip_image_last": last}
            images = background_edit_images(scene, "clip_last")
            self.assertEqual(images, [os.path.abspath(clip), os.path.abspath(last)])


if __name__ == "__main__":
    unittest.main()
