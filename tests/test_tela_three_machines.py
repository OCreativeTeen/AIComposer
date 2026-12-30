
"""2026-12-23: 三台 tela（asus-ai、I12700、AMD-5600）一起做全集。"""
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from utility import minimax_dual as mmd  # noqa: E402
from utility.minimax_dual import DualRunner  # noqa: E402


def _run(servers, generate, jobs, timeout=10):
    done = threading.Event()
    box = {}

    def finish(rows):
        box["rows"] = rows
        done.set()

    logs = []
    r = DualRunner(servers, generate, lambda fn: fn(), lambda scene, p, cb: cb(True, ""), logs.append, finish)
    r.start()
    for j in jobs:
        r.add(j)
    r.close()
    assert done.wait(timeout), "调度没有收尾"
    return box["rows"], logs


class ThreeTelaMachinesTest(unittest.TestCase):
    def test_tela_list_has_amd5600_and_comfy_list_unchanged(self):
        self.assertEqual(mmd.dual_servers("minimax_tela"),
                         ["minimax_tela_i12700", "minimax_tela_amd5600"])
        self.assertEqual(mmd.server_url("minimax_tela_amd5600"), config.TELA_BRIDGE_URL_AMD5600)
        self.assertEqual(mmd.server_label("minimax_tela_amd5600"), "MiniMax tela AMD-5600")
        self.assertEqual(mmd.dual_servers("minimax_5070ti"), ["minimax_5070ti"])

    def test_three_machines_run_three_scenes_at_once(self):
        servers = mmd.dual_servers("minimax_tela")
        n_srv = len(servers)
        active, peak, used = {}, {"n": 0}, set()
        lock = threading.Lock()
        gate = threading.Barrier(n_srv, timeout=5)

        def generate(job, key, status):
            with lock:
                active[key] = active.get(key, 0) + 1
                self.assertEqual(active[key], 1, "一台同时只能一场")
                peak["n"] = max(peak["n"], sum(active.values()))
                used.add(key)
            if job["i"] < n_srv:
                gate.wait()  # 前几场要各台同时在做才能一起过
            time.sleep(0.02)
            with lock:
                active[key] -= 1
            return __file__

        rows, _ = _run(servers, generate, [{"i": i, "label": str(i), "scene": {}, "server": ""} for i in range(9)])
        self.assertEqual([r["i"] for r in rows], list(range(9)))
        self.assertTrue(all(r["ok"] for r in rows), rows)
        self.assertEqual(peak["n"], n_srv)
        self.assertEqual(used, set(servers))

    def test_one_down_leaves_the_other_two_working(self):
        servers = mmd.dual_servers("minimax_tela")
        calls = []

        def generate(job, key, status):
            calls.append((job["i"], key))
            if key == "minimax_tela_amd5600":
                raise requests.ConnectionError("down")
            time.sleep(0.02)
            return __file__

        rows, _ = _run(servers, generate, [{"i": i, "label": str(i), "scene": {}, "server": ""} for i in range(6)])
        self.assertTrue(all(r["ok"] for r in rows), rows)
        self.assertLessEqual(sum(1 for _, k in calls if k == "minimax_tela_amd5600"), 1)

    def test_pick_single_server_can_choose_amd5600(self):
        class R:
            def __init__(self, d):
                self.d = d

            def raise_for_status(self):
                pass

            def json(self):
                return self.d

        def fake_get(url, timeout=None):
            if "192.168.1.102" in url:
                return R({"ok": True, "busy": None, "queued": 0})
            return R({"ok": True, "busy": "job", "queued": 1})

        with mock.patch.object(mmd.requests, "get", fake_get):
            self.assertEqual(mmd.pick_single_server("minimax_tela"), "minimax_tela_amd5600")


if __name__ == "__main__":
    unittest.main()
