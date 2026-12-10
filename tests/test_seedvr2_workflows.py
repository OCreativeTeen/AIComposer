"""2026-12-08: Qwen-Image-Edit-2511 / SeedVR2 / Qwen + SeedVR2 workflows (offline)."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_comfy_edit_prompts import sdp  # noqa: E402  (same offline loader as the other ComfyUI tests)


def _wf(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


class WorkflowFilesTest(unittest.TestCase):
    def test_files_and_models(self):
        q = _wf(sdp.QN_EDIT_API_WORKFLOW)
        self.assertEqual(os.path.basename(sdp.QN_EDIT_API_WORKFLOW), "qwen2511_edit_3ref_api.json")
        self.assertEqual(q["30"]["inputs"]["unet_name"], "qwen_image_edit_2511_int8_convrot.safetensors")
        self.assertEqual(q["31"]["inputs"]["lora_name"], "Qwen-Image-Edit-2511-Lightning-8steps-V1.0-bf16.safetensors")
        self.assertEqual(q["37"]["inputs"]["steps"], 8)
        self.assertEqual(q["117"]["class_type"], "ImageScaleToTotalPixels")
        s = _wf(sdp.SEEDVR2_API_WORKFLOW)
        self.assertEqual(s["sv_unet"]["inputs"]["unet_name"], "seedvr2_7b_int8_convrot.safetensors")
        self.assertEqual(s["sv_vae"]["inputs"]["vae_name"], "seedvr2_ema_vae_fp16.safetensors")
        c = _wf(sdp.QN_SEEDVR2_API_WORKFLOW)
        self.assertEqual(c["sv_resize"]["inputs"]["input"], ["38", 0])
        self.assertNotIn("9", c)
        p = _wf(sdp.QN_PORTRAIT_API_WORKFLOW)
        self.assertEqual(p["30"]["inputs"]["unet_name"], "qwen_image_edit_2511_int8_convrot.safetensors")
        for wf in (q, s, c, p):
            self.assertFalse(any("2509" in json.dumps(n) or "moss" in json.dumps(n).lower() for n in wf.values()))


class BuilderTest(unittest.TestCase):
    def test_qwen_prompt_goes_through_reference_latent_node(self):
        wf = sdp.build_qwen_edit_prompt(_wf(sdp.QN_EDIT_API_WORKFLOW), base_name="b.png", ref_names=["r.png"],
                                        prompt="P", seed=5, negative="N")
        self.assertEqual(wf["39"]["inputs"]["prompt"], "P")
        self.assertEqual(wf["36"]["inputs"]["prompt"], "N")
        self.assertEqual(wf["37"]["inputs"]["positive"], ["41", 0])
        self.assertEqual(wf["50"]["inputs"]["image"], "r.png")
        self.assertNotIn("51", wf)
        self.assertNotIn("image3", wf["39"]["inputs"])
        self.assertEqual(wf["9"]["inputs"]["filename_prefix"], "qwen_edit")

    def test_seedvr2_builder_sets_exact_size(self):
        wf = sdp.build_seedvr2_prompt(_wf(sdp.SEEDVR2_API_WORKFLOW), base_name="x.png", width=1080, height=1920,
                                      seed=3, filename_prefix="sv_t")
        self.assertEqual(wf["1"]["inputs"]["image"], "x.png")
        r = wf["sv_resize"]["inputs"]
        self.assertEqual((r["resize_type"], r["resize_type.width"], r["resize_type.height"], r["resize_type.crop"]),
                         ("scale dimensions", 1080, 1920, "center"))
        self.assertNotIn("resize_type.multiplier", r)
        self.assertEqual(wf["sv_ks"]["inputs"]["seed"], 3)
        self.assertEqual(wf["sv_save"]["inputs"]["filename_prefix"], "sv_t")

    def test_combined_builder(self):
        wf = sdp.build_qwen_seedvr2_prompt(
            _wf(sdp.QN_SEEDVR2_API_WORKFLOW), base_name="b.png", ref_names=[], prompt="P", seed=7,
            width=1360, height=768, base_size=(1920, 1080), target_width=1920, target_height=1080)
        saves = sdp._find_nodes(wf, "SaveImage")
        self.assertEqual(saves, ["sv_save"])
        self.assertEqual(wf["39"]["inputs"]["prompt"], "P")
        self.assertEqual(wf["sv_resize"]["inputs"]["input"], ["38", 0])
        self.assertEqual((wf["sv_resize"]["inputs"]["resize_type.width"],
                          wf["sv_resize"]["inputs"]["resize_type.height"]), (1920, 1080))
        self.assertEqual(sdp._qwen_ksampler_id(wf), "37")
        self.assertAlmostEqual(wf["117"]["inputs"]["megapixels"], 1360 * 768 / 1048576.0, places=3)

    def test_target_sizes_keep_aspect(self):
        self.assertEqual(sdp.seedvr2_target_size((1920, 1080)), (1920, 1080))
        self.assertEqual(sdp.seedvr2_target_size((1360, 768)), (1920, 1080))  # not 1392x752
        self.assertEqual(sdp.seedvr2_target_size((768, 1360)), (1080, 1920))
        self.assertEqual(sdp.seedvr2_target_size((1000, 1000)), (1920, 1920))
        self.assertEqual(sdp.seedvr2_target_size(None), ())


class DispatchTest(unittest.TestCase):
    def test_backend_names(self):
        for raw, want in (("qn", "qn"), ("Qwen", "qn"), ("moss", "seedvr2"), ("SeedVR2", "seedvr2"),
                          ("qn_seedvr2", "qn_seedvr2"), ("Qwen + SeedVR2", "qn_seedvr2"), ("grok", ""), ("", "")):
            self.assertEqual(sdp.comfy_image_backend(raw), want, raw)

    def test_routes(self):
        seen = []
        with mock.patch.object(sdp, "generate_image_qwen_edit", lambda p, i, **k: seen.append(("qn", k)) or "Q"), \
                mock.patch.object(sdp, "generate_image_seedvr2_enhance", lambda p, i, **k: seen.append(("sv", k)) or "S"):
            self.assertEqual(sdp.generate_image_comfy("qn", "p", ["a"], quality_restyle=True), "Q")
            self.assertEqual(sdp.generate_image_comfy("moss", "p", ["a"], quality_restyle=True), "S")
            self.assertEqual(sdp.generate_image_comfy("qn_seedvr2", "p", ["a"]), "Q")
        self.assertEqual(seen[0], ("qn", {"quality_restyle": True}))
        self.assertEqual(seen[1], ("sv", {}))
        self.assertEqual(seen[2], ("qn", {"then_seedvr2": True}))
        with self.assertRaises(ValueError):
            sdp.generate_image_comfy("grok", "p", ["a"])

    def test_seedvr2_and_qwen_use_asus2060_by_default(self):
        src = (ROOT / "config.py").read_text(encoding="utf-8")
        self.assertIn('COMFYUI_SEEDVR2_URL = _env("COMFYUI_SEEDVR2_URL", COMFYUI_QN_URL)', src)
        self.assertIn('COMFYUI_QN_URL = _env("COMFYUI_QN_URL", "http://192.168.1.30:8188")', src)


if __name__ == "__main__":
    unittest.main()
