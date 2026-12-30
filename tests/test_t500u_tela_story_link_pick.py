"""t500u: 选了「MiniMax H3 tela 双机」时，表演故事 · 连接 单场提交不能去查 ComfyUI（8188）。

原来 _start_link_one 传空机器 key，minimax_generate 把 backend 当成 "minimax_dual" 走 pick_dual_server()，
它永远只查两台 ComfyUI → tela 机器好好的也报「两台 ComfyUI 都连不上」。
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

from utility import minimax_dual as mmd  # noqa: E402

TELA_A, TELA_B = "minimax_tela", "minimax_tela_i12700"
COMFY_A, COMFY_B = "minimax_5070ti", "minimax_5060"


class _R:
    def __init__(self, data):
        self._d = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


def _fake_get(urls, comfy_up=False):
    def get(url, timeout=0):
        urls.append(url)
        if url.endswith("/health"):
            return _R({"ok": True, "busy": None, "queued": 0})
        if comfy_up:
            return _R({"queue_running": [], "queue_pending": []})
        raise requests.ConnectionError("comfy down")
    return get


class PickDualServerTest(unittest.TestCase):
    def _pick(self, backend, comfy_up=False):
        urls = []
        with mock.patch.object(mmd.requests, "get", _fake_get(urls, comfy_up)), \
                mock.patch.object(mmd, "last_server", return_value=""), \
                mock.patch.object(mmd, "remember_last"):
            key = mmd.pick_dual_server(None, backend)
        return key, urls

    def test_tela_backend_probes_only_tela(self):
        key, urls = self._pick("minimax_tela")
        self.assertIn(key, (TELA_A, TELA_B, "minimax_tela_amd5600"))
        self.assertTrue(urls and all(u.endswith(":8766/health") for u in urls), urls)

    def test_comfy_backend_probes_only_comfy(self):
        key, urls = self._pick("minimax_5070ti", comfy_up=True)
        self.assertIn(key, (COMFY_A, COMFY_B))
        self.assertTrue(urls and all(u.endswith(":8188/queue") for u in urls), urls)

    def test_no_backend_keeps_old_comfy_behaviour(self):
        key, urls = self._pick(None, comfy_up=True)
        self.assertIn(key, (COMFY_A, COMFY_B))

    def test_error_names_the_right_kind(self):
        def down(url, timeout=0):
            raise requests.ConnectionError("x")
        with mock.patch.object(mmd.requests, "get", down), mock.patch.object(mmd, "last_server", return_value=""):
            with self.assertRaises(RuntimeError) as c1:
                mmd.pick_dual_server(None, "minimax_tela")
            with self.assertRaises(RuntimeError) as c2:
                mmd.pick_dual_server(None, "minimax_5060")
        self.assertIn("2 台 tela 都连不上", str(c1.exception))  # t503u: 185 专跑 LTX-2.5，tela 两台
        self.assertIn("MiniMax tela", str(c1.exception))
        self.assertIn("两台 ComfyUI 都连不上", str(c2.exception))

    def test_generate_dual_key_uses_video_backend(self):
        """minimax_generate(backend='minimax_dual', 没有 server_key) 要按 extra['video_backend'] 挑。"""
        seen = {}

        def fake_pick(status=None, backend=None):
            seen["backend"] = backend
            raise RuntimeError("stop")

        with mock.patch.object(mmd, "pick_dual_server", fake_pick):
            with self.assertRaises(RuntimeError):
                mmd.minimax_generate("p", None, [], {"video_backend": "minimax_tela"}, ".", "minimax_dual")
        self.assertEqual(seen.get("backend"), "minimax_tela")


class StoryLinkSourceTest(unittest.TestCase):
    def test_start_link_one_uses_the_table_and_closes(self):
        src = (ROOT / "gui" / "video_prompt_dialog.py").read_text(encoding="utf-8")
        a = src.index("def _start_link_one")
        b = src.index("def _dlg_ok", a)
        body = src[a:b]
        self.assertIn("start_link_workers", body)
        self.assertIn("LinkTable", body)
        self.assertNotIn("pick_single_server", body)
        self.assertIn("dlg.destroy()", body)


if __name__ == "__main__":
    unittest.main()
