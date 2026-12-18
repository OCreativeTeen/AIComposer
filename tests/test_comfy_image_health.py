"""启动自检记下图片机的 Qwen / SeedVR2。不健康就不再用。"""
import os
import tempfile
import unittest

from utility import comfy_image_health as health
from utility.image_hd import ensure_slot_hd


class JudgeTest(unittest.TestCase):
    def test_missing_nodes_mark_that_workflow_down(self):
        got = health.judge_workflows(["KSampler", "TextEncodeQwenImageEditPlus", "CFGNorm",
                                      "FluxKontextMultiReferenceLatentMethod", "ModelSamplingAuraFlow"])
        self.assertTrue(got["qwen"])
        self.assertFalse(got["seedvr2"])
        self.assertIn("SeedVR2Conditioning", got["seedvr2_missing"])

    def test_until_startup_checks_the_backends_stay_available(self):
        health._STATE["checked"] = False
        health._STATE["qwen"] = False
        health._STATE["seedvr2"] = False
        self.assertTrue(health.backend_available("qn"))
        self.assertTrue(health.backend_available("seedvr2"))

    def test_after_a_failed_check_those_backends_are_off(self):
        health.remember({"qwen": False, "seedvr2": True})
        self.assertFalse(health.backend_available("qn"))
        self.assertFalse(health.backend_available("qn_seedvr2"))
        self.assertTrue(health.backend_available("seedvr2"))
        self.assertTrue(health.backend_available("grok"))
        health.remember({"qwen": False, "seedvr2": False})
        self.assertFalse(health.backend_available("seedvr2"))

    def test_video_repair_is_skipped_when_seedvr2_is_down(self):
        health.remember({"qwen": False, "seedvr2": False})
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.png")
            with open(path, "wb") as fh:
                fh.write(b"x")
            scene = {"clip_image": path}
            called = []
            got = ensure_slot_hd(scene, "clip_image", enhancer=lambda p: called.append(p))
        self.assertEqual(got, path)
        self.assertEqual(called, [])
        health._STATE["checked"] = False
        health._STATE["qwen"] = True
        health._STATE["seedvr2"] = True


if __name__ == "__main__":
    unittest.main()
