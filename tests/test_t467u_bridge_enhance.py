"""t467u (MWCA-6): 承接场的首尾两张图插入后先在后台增强（提高分辨率 / 尾帧增强那一套），失败就用复制来的原图。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.test_video_speaker_semantics import _install_stubs  # noqa: E402


class BridgeEnhanceTest(unittest.TestCase):
    def setUp(self):
        _install_stubs()
        from utility import bridge_enhance as be

        self.be = be
        self.tmp = tempfile.mkdtemp()
        self.start = self._file("start.webp", b"S")
        self.last = self._file("last.webp", b"L")
        self.scene = {"id": 77, "clip_image": self.start, "clip_image_last": self.last}

    def _file(self, name, data):
        p = os.path.join(self.tmp, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def _enhancer(self, ok=True):
        seen = []

        def enh(path):
            seen.append(open(path, "rb").read())
            if not ok:
                return path, False, "ComfyUI 不通"
            out = path + ".up.png"
            with open(out, "wb") as f:
                f.write(b"UP" + open(path, "rb").read())
            return out, True, "1920x1080"

        return enh, seen

    def _replace(self):
        writes = []

        def rep(scene, key, path):
            new = os.path.join(self.tmp, f"{key}_new.png")
            with open(new, "wb") as f:
                f.write(open(path, "rb").read())
            scene[key] = new
            writes.append(key)
            return new

        return rep, writes

    def test_both_images_enhanced_and_saved(self):
        enh, seen = self._enhancer()
        rep, writes = self._replace()
        done = []
        ok = self.be.start_bridge_enhance(self.scene, mode="qn", enhancer=enh, replace=rep, run_async=False,
                                          on_done=done.append)
        self.assertTrue(ok)
        self.assertEqual(sorted(seen), [b"L", b"S"])  # 两张都送去增强（各自一份临时拷贝）
        self.assertEqual(writes, ["clip_image", "clip_image_last"])
        self.assertEqual(open(self.scene["clip_image"], "rb").read(), b"UPS")
        self.assertEqual(open(self.scene["clip_image_last"], "rb").read(), b"UPL")
        self.assertEqual(done, [["clip_image", "clip_image_last"]])
        self.assertFalse(self.be.is_pending(self.scene))

    def test_failure_keeps_copied_original(self):
        enh, _seen = self._enhancer(ok=False)
        rep, writes = self._replace()
        done = []
        self.be.start_bridge_enhance(self.scene, mode="qn", enhancer=enh, replace=rep, run_async=False,
                                     on_done=done.append)
        self.assertEqual(writes, [])
        self.assertEqual(self.scene["clip_image"], self.start)
        self.assertEqual(self.scene["clip_image_last"], self.last)
        self.assertEqual(done, [[]])
        self.assertFalse(self.be.is_pending(self.scene))

    def test_enhancer_exception_falls_back(self):
        def boom(_p):
            raise RuntimeError("超时")

        rep, writes = self._replace()
        self.be.start_bridge_enhance(self.scene, mode="qn", enhancer=boom, replace=rep, run_async=False)
        self.assertEqual(writes, [])
        self.assertEqual(self.scene["clip_image"], self.start)

    def test_slot_changed_meanwhile_not_overwritten(self):
        enh, _seen = self._enhancer()
        rep, writes = self._replace()
        held = []
        self.be.start_bridge_enhance(self.scene, mode="qn", enhancer=enh, replace=rep, run_async=False,
                                     dispatch=held.append)
        self.assertTrue(self.be.is_pending(self.scene))  # 结果还没写回：仍是「增强中」
        self.scene["clip_image"] = self._file("user.webp", b"U")  # 期间用户换了起始图
        held[0]()
        self.assertEqual(writes, ["clip_image_last"])
        self.assertEqual(open(self.scene["clip_image"], "rb").read(), b"U")
        self.assertFalse(self.be.is_pending(self.scene))

    def test_scene_gone(self):
        enh, _seen = self._enhancer()
        rep, writes = self._replace()
        self.be.start_bridge_enhance(self.scene, mode="qn", enhancer=enh, replace=rep, run_async=False,
                                     still_valid=lambda: False)
        self.assertEqual(writes, [])

    def test_pending_expires_and_mode(self):
        self.be.mark_pending(self.scene)
        self.assertTrue(self.be.is_pending(self.scene))
        self.assertFalse(self.be.is_pending(self.scene, max_age=0))
        self.be.clear_pending(self.scene)
        self.assertFalse(self.be.is_pending(self.scene))
        # 2026-12-08: 增强修复一律 SeedVR2
        self.assertEqual(self.be.bridge_enhance_mode({"video_prompt": {"last_frame_enhance": "none"}}), "seedvr2")
        self.assertEqual(self.be.bridge_enhance_mode({"video_prompt": {"last_frame_enhance": "moss"}}), "seedvr2")
        self.assertFalse(self.be.start_bridge_enhance({"id": 5}, mode="qn", run_async=False))

    def test_default_enhancer_is_upscale_workflow(self):
        src = Path(ROOT, "utility/bridge_enhance.py").read_text(encoding="utf-8")
        self.assertIn("vs.enhance_segment_last_frame(p, mode=m, style=style, status=_status, account=account)", src)


class WiringTest(unittest.TestCase):
    def test_insert_and_dialog_wait(self):
        st = Path(ROOT, "gui/workflow/wf_scene_structure.py").read_text(encoding="utf-8")
        self.assertIn("self._enhance_bridge_images(dup)  # t467u", st)
        self.assertIn("bridge_enhance.start_bridge_enhance(", st)
        self.assertIn("dispatch=lambda fn: self.root.after(0, fn)", st)
        dlg = Path(ROOT, "gui/video_prompt_dialog.py").read_text(encoding="utf-8")
        self.assertIn("_bridge_enh.is_pending(scenes[0])", dlg)
        self.assertIn("dlg.after(3000, lambda: on_go(backend, account, deliver=deliver, quiet=quiet))", dlg)
        a = dlg.index("_bridge_enh.is_pending(scenes[0])")
        b = dlg.index("_last_path = _frame_path(_last_token)")
        self.assertLess(a, b)  # 等完才去取首尾图


if __name__ == "__main__":
    unittest.main()
