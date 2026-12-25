"""2026-12-08c: 「MiniMax 双机」换成「MiniMax tela」（asus-ai 上的 tela）。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402


class TelaConfigTest(unittest.TestCase):
    def test_options_and_legacy_dual(self):
        opts = dict(config.minimax_backend_options())
        self.assertEqual(opts.get("minimax_tela"), "MiniMax tela asus-ai")
        self.assertEqual(opts.get("minimax_tela_i12700"), "MiniMax tela I12700")
        self.assertNotIn("minimax_dual", opts)
        # 2026-12-08g: 旧的 minimax_dual（原 ComfyUI 双机）回到 ComfyUI
        self.assertEqual(config.minimax_variant_key("minimax_dual"), config.MINIMAX_DEFAULT_VARIANT)
        self.assertEqual(config.minimax_variant_key("minimax_tela"), "minimax_tela")
        self.assertEqual(config.minimax_variant_key("minimax_tela_i12700"), "minimax_tela_i12700")
        self.assertTrue(config.is_tela("minimax_tela_i12700") and config.is_tela("minimax_tela"))
        self.assertFalse(config.is_tela("minimax_5070ti") or config.is_tela("minimax_dual"))
        self.assertEqual(config.tela_variant("minimax_tela_i12700")["url"], config.TELA_BRIDGE_URL_I12700)
        # 2026-12-23: AMD-5600（192.168.1.102）加进 tela
        self.assertEqual(opts.get("minimax_tela_amd5600"), "MiniMax tela AMD-5600")
        self.assertEqual(config.minimax_variant_key("minimax_tela_amd5600"), "minimax_tela_amd5600")
        self.assertTrue(config.is_tela("minimax_tela_amd5600"))
        self.assertEqual(config.tela_variant("minimax_tela_amd5600")["url"], "http://192.168.1.102:8766")
        self.assertEqual(list(config.TELA_VARIANTS), ["minimax_tela", "minimax_tela_i12700", "minimax_tela_amd5600"])
        self.assertEqual(list(config.MINIMAX_VARIANTS), ["minimax_5070ti", "minimax_5060"])  # ComfyUI 仍是两台
        self.assertTrue(config.TELA_BRIDGE_URL_I12700.startswith("http://192.168.1.36"))
        self.assertEqual(config.minimax_variant_key("minimax_5070ti"), "minimax_5070ti")
        self.assertEqual(config.minimax_variant_key("minimax_xyz"), config.MINIMAX_DEFAULT_VARIANT)
        self.assertTrue(config.is_minimax("minimax_tela"))
        self.assertTrue(config.TELA_BRIDGE_URL.startswith("http://"))

    def test_dialog_radio_label(self):
        src = (ROOT / "gui" / "video_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertIn("MINIMAX_TELA_DUAL_LABEL", src)
        self.assertIn("(_mm_single, _cfg_prefs.MINIMAX_COMFY_DUAL_LABEL)", src)
        self.assertNotIn('"MiniMax 单机")', src)
        self.assertEqual(config.MINIMAX_COMFY_DUAL_LABEL, "MiniMax H3 ComfyUI 双机")
        self.assertEqual(config.MINIMAX_TELA_DUAL_LABEL, "MiniMax H3 tela 双机")


class TelaMediaStampTest(unittest.TestCase):
    def test_two_jobs_in_the_same_second_get_different_temp_names(self):
        from utility.tela_video import media_stamp

        first = media_stamp()
        second = media_stamp()
        self.assertNotEqual(first, second)
        self.assertRegex(first, r"^\d{8}_\d{6}_[0-9a-f]{8}$")


class TelaRequestTest(unittest.TestCase):
    def test_picture_order_and_pins(self):
        from utility.tela_video import build_tela_request

        with tempfile.TemporaryDirectory() as d:
            paths = []
            for n in ("scene", "last", "a", "b"):
                p = os.path.join(d, n + ".png")
                Path(p).write_bytes(n.encode())
                paths.append(p)
            body = build_tela_request(prompt="x", frames=124, width=1344, height=768, seed=7, first_path=paths[0],
                                      last_path=paths[1], ref_paths=paths[2:])
            self.assertEqual([r["name"] for r in body["refs"]],
                             ["p1_scene.png", "p2_last.png", "p3_portrait.png", "p4_portrait.png"])
            self.assertEqual(body["pins"], [0, 123, None, None])
            self.assertEqual((body["size"], body["frames"], body["seed"], body["steps"], body["shift"]),
                             ("1344x768", 124, 7, 8, "12/3"))
            self.assertIsNone(body["audio"])
            body = build_tela_request(prompt="x", frames=124, width=768, height=1344, seed=1, first_path=paths[0],
                                      ref_paths=paths[2:3])
            self.assertEqual(body["pins"], [0, None])
            self.assertEqual(body["size"], "768x1344")


class TelaRoutingTest(unittest.TestCase):
    def _run(self, backend, **kw):
        from utility import minimax_dual as mmd

        seen = {}

        def fake_one(_sdp, img, p, secs, w, h, out, v, st, aud, last, refs=None):
            seen.update(v=v, img=img, refs=refs, out=out, w=w, h=h)
            return out

        with tempfile.TemporaryDirectory() as d:
            imgs = [os.path.join(d, "scene.png"), os.path.join(d, "face.png")]
            for p in imgs:
                Path(p).write_bytes(b"x")
            with mock.patch.object(mmd, "_generate_one", fake_one), \
                    mock.patch.object(mmd, "pick_dual_server", side_effect=AssertionError("no dual pick")):
                out = mmd.minimax_generate("prompt <Picture 1>", None, imgs,
                                           {"duration": "5s", "portrait_refs": 1, "h3_workflow": "r2v_fast8"},
                                           d, backend, status=lambda m: None, **kw)
        return seen, out

    def test_server_key_picks_machine(self):  # 2026-12-08g: 双机调度传 server_key
        seen, out = self._run("minimax_tela", server_key="minimax_tela_i12700")
        self.assertTrue(seen["v"].get("tela"))
        self.assertEqual(seen["v"]["url"], config.TELA_BRIDGE_URL_I12700)
        self.assertTrue(os.path.basename(out).endswith("_tela_i12700.mp4"))
        seen, out = self._run("minimax_5070ti", server_key="minimax_5060")
        self.assertFalse(seen["v"].get("tela"))
        self.assertEqual(seen["v"]["key"], "minimax_5060")

    def test_pinned_machine_only_same_kind(self):
        seen, _ = self._run("minimax_tela_i12700")
        self.assertEqual(seen["v"]["url"], config.TELA_BRIDGE_URL_I12700)
        # 窗口钉住的 ComfyUI 机器不会把 tela 的场送到 ComfyUI
        seen, _ = self._run_extra("minimax_tela", {"minimax_server": "minimax_5060"})
        self.assertTrue(seen["v"].get("tela"))
        seen, _ = self._run_extra("minimax_tela", {"minimax_server": "minimax_tela_i12700"})
        self.assertEqual(seen["v"]["key"], "minimax_tela_i12700")

    def _run_extra(self, backend, more):
        from utility import minimax_dual as mmd

        seen = {}

        def fake_one(_sdp, img, p, secs, w, h, out, v, st, aud, last, refs=None):
            seen.update(v=v)
            return out

        with tempfile.TemporaryDirectory() as d:
            img = os.path.join(d, "scene.png")
            Path(img).write_bytes(b"x")
            with mock.patch.object(mmd, "_generate_one", fake_one):
                out = mmd.minimax_generate("p", img, [img], dict({"duration": "5s"}, **more), d, backend,
                                           status=lambda m: None)
        return seen, out

    def test_tela_goes_to_tela(self):
        for b in ("minimax_tela",):
            seen, out = self._run(b)
            self.assertTrue(seen["v"].get("tela"), b)
            self.assertEqual(seen["v"]["url"], config.TELA_BRIDGE_URL)
            self.assertTrue(os.path.basename(out).endswith("_tela.mp4"))
            self.assertEqual(len(seen["refs"]), 1)

    def test_single_stays_comfy(self):
        seen, out = self._run("minimax_5070ti")
        self.assertFalse(seen["v"].get("tela"))
        self.assertEqual(seen["v"]["key"], "minimax_5070ti")

    def test_dispatch_calls_tela(self):
        from utility import minimax_dual as mmd

        with mock.patch("utility.tela_video.generate_video_tela", return_value="ok.mp4") as g:
            r = mmd._generate_one(None, "a.png", "p", 5.0, 1344, 768, "o.mp4",
                                  {"tela": True, "url": "http://t"}, None, None, None, refs=["b.png"])
        self.assertEqual(r, "ok.mp4")
        self.assertEqual(g.call_args.kwargs["server"], "http://t")
        self.assertEqual(g.call_args.kwargs["ref_image_paths"], ["b.png"])


if __name__ == "__main__":
    unittest.main()
