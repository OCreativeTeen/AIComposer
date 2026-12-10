"""2026-12-08f: MiniMax tela 任何长度都不降分辨率，一律 1344x768（竖屏 768x1344）；ComfyUI 单机照旧分档。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from utility import sd_image_processor as sdp  # noqa: E402


class SizeTest(unittest.TestCase):
    def size(self, secs, tela, orient="landscape", audio=None):
        kw = {"max_frames": 362 if tela else None, "tela": tela}
        if audio is not None:
            return sdp.minimax_size_for(orient, 5, True, audio, **kw)[:2]
        return sdp.minimax_size_for(orient, secs, False, None, **kw)[:2]

    def test_tela_above_277_keeps_1344x768(self):
        for secs in (12.25, 13.0, 14.0, 15.083, 20.0):
            self.assertEqual(self.size(secs, True), (1344, 768), secs)
            self.assertEqual(self.size(secs, True, "portrait"), (768, 1344), secs)

    def test_tela_audio_above_277_keeps_1344x768(self):
        self.assertEqual(self.size(0, True, audio=14.0), (1344, 768))
        self.assertEqual(self.size(0, True, "portrait", audio=15.0), (768, 1344))

    def test_tela_every_frame_count_is_1344x768(self):
        # 2026-12-08f: tela 任何长度都不降分辨率（包括 193–277 帧、分段音频的每一段）
        for secs in (3, 5, 8, 8.7, 9.4, 11.54, 12.25, 15.083):
            self.assertEqual(self.size(secs, True), (1344, 768), secs)
            self.assertEqual(self.size(secs, True, "portrait"), (768, 1344), secs)
        for audio in (5.0, 10.0, 14.0):
            self.assertEqual(self.size(0, True, audio=audio), (1344, 768), audio)
            self.assertEqual(self.size(0, True, "portrait", audio=audio), (768, 1344), audio)

    def test_comfy_tiers_unchanged(self):
        for secs, want in ((5, (1344, 768)), (8, (1344, 768)), (8.7, (1312, 736)), (9.4, (1184, 672)),
                           (11.54, (1184, 672))):
            self.assertEqual(self.size(secs, False), want, ("comfy", secs))
            self.assertEqual(self.size(secs, False, "portrait"), (want[1], want[0]), ("comfy portrait", secs))

def test_comfy_long_still_tiered(self):
        self.assertEqual(self.size(15.083, False), (1184, 672))
        self.assertEqual(self.size(0, False, audio=14.0), (1184, 672))


class RoutingSizeTest(unittest.TestCase):
    def _run(self, backend, frames, audio=None):
        from utility import minimax_dual as mmd

        seen = {}

        def fake_one(_sdp, img, p, secs, w, h, out, v, st, aud, last, refs=None):
            seen.update(w=w, h=h, frames=sdp.minimax_h3_frames(secs))
            return out

        with tempfile.TemporaryDirectory() as d:
            imgs = [os.path.join(d, "scene.png"), os.path.join(d, "face.png")]
            for p in imgs:
                Path(p).write_bytes(b"x")
            extra = {"duration": f"{frames / 24:.10g}s", "h3_frames": frames, "portrait_refs": 1,
                     "h3_workflow": "r2v_fast8", "orientation": "landscape"}
            with mock.patch.object(mmd, "_generate_one", fake_one):
                mmd.minimax_generate("p", None, imgs, extra, d, backend, status=lambda m: None)
        return seen

    def test_tela_362_is_1344x768(self):
        s = self._run("minimax_tela", 362)
        self.assertEqual((s["w"], s["h"]), (1344, 768))
        self.assertEqual(s["frames"], 362)

    def test_comfy_277_is_1184x672(self):
        s = self._run("minimax_5070ti", 277)
        self.assertEqual((s["w"], s["h"]), (1184, 672))

    def test_tela_short_is_1344x768(self):
        s = self._run("minimax_tela", 124)
        self.assertEqual((s["w"], s["h"]), (1344, 768))


if __name__ == "__main__":
    unittest.main()
