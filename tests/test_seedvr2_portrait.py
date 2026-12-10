"""2026-12-08b: actor-portrait window: MOSS option -> SeedVR2 (enhance existing portrait only); offline."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class PortraitSeedvr2Test(unittest.TestCase):
    def setUp(self):
        from PIL import Image

        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "p.png")
        Image.new("RGB", (480, 560), (9, 9, 9)).save(self.src)
        self.dest = os.path.join(self.tmp, "dest.png")

    def test_edit_seedvr2_and_legacy_moss(self):
        from PIL import Image

        from utility import portrait_gen

        for backend in ("seedvr2", "moss"):
            seen = {}

            def fake(prompt, images, **kw):
                seen.update(prompt=prompt, images=list(images), kw=kw)
                return Image.new("RGB", (960, 1120))

            sd = mock.MagicMock(generate_image_seedvr2_enhance=fake)
            with mock.patch.dict(sys.modules, {"utility.sd_image_processor": sd}), \
                    mock.patch.object(portrait_gen, "save_portrait", lambda img, dest: dest):
                res = portrait_gen.edit_portrait(self.src, self.dest, fyi="", backend=backend)  # FYI not needed
            self.assertTrue(res["ok"], res)
            self.assertEqual(seen["images"], [self.src])
            self.assertEqual(seen["kw"]["long_side"], 1120)  # 2 x 560, clamped to 1024..2048

    def test_generate_seedvr2_refused(self):
        from utility import portrait_gen

        for backend in ("seedvr2", "moss"):
            res = portrait_gen.generate_portrait("a/b/c/d", [], self.dest, backend=backend)
            self.assertFalse(res["ok"])
            self.assertIn("不能凭空生成", res["error"])

    def test_edit_without_source_fails_cleanly(self):
        from utility import portrait_gen

        res = portrait_gen.edit_portrait(os.path.join(self.tmp, "nope.png"), self.dest, fyi="", backend="seedvr2")
        self.assertFalse(res["ok"])

    def test_widget_has_seedvr2_not_moss(self):
        src = (ROOT / "gui" / "actor_portrait_widgets.py").read_text(encoding="utf-8")
        self.assertIn('"seedvr2": "ComfyUI SeedVR2', src)
        self.assertNotIn("ComfyUI MOSS", src)
        self.assertIn('backend.get() == "seedvr2" and task == "generate"', src)


if __name__ == "__main__":
    unittest.main()
