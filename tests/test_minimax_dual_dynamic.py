"""2026-12-08g: 双机动态队列（ComfyUI / tela 一样）：每台同时一场，先做完的拿下一场；掉线 / 失败不丢场。"""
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

from utility.minimax_dual import DualRunner  # noqa: E402

A, B = "minimax_tela", "minimax_tela_i12700"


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


class DynamicQueueTest(unittest.TestCase):
    def test_fast_machine_takes_more_and_results_stay_in_order(self):
        seen, active, peak = [], {}, {"n": 0}
        lock = threading.Lock()

        def generate(job, key, status):
            with lock:
                active[key] = active.get(key, 0) + 1
                self.assertEqual(active[key], 1, "一台同时只能一场")
                peak["n"] = max(peak["n"], sum(active.values()))
            time.sleep(0.30 if key == A else 0.05)
            with lock:
                active[key] -= 1
                seen.append((job["i"], key))
            return __file__

        rows, _ = _run([A, B], generate, [{"i": i, "label": f"第{i + 1}场", "scene": {}, "server": ""} for i in range(6)])
        self.assertEqual([r["i"] for r in rows], list(range(6)))
        self.assertTrue(all(r["ok"] for r in rows))
        by = {}
        for i, k in seen:
            by.setdefault(k, []).append(i)
        self.assertGreater(len(by[B]), len(by[A]))  # 快的那台多做
        self.assertEqual(peak["n"], 2)  # 两台同时在做
        self.assertEqual(sorted(i for i, _ in seen), list(range(6)))

    def test_unreachable_machine_hands_everything_to_the_other(self):
        calls = []

        def generate(job, key, status):
            calls.append((job["i"], key))
            if key == A:
                raise requests.ConnectionError("down")
            time.sleep(0.02)
            return __file__

        rows, logs = _run([A, B], generate, [{"i": i, "label": str(i), "scene": {}, "server": ""} for i in range(4)])
        self.assertTrue(all(r["ok"] for r in rows), rows)
        self.assertTrue(all(r["server"] for r in rows))
        self.assertLessEqual(sum(1 for _, k in calls if k == A), 1)  # 掉线后不再分给它
        self.assertTrue(any("连不上" in m for m in logs))

    def test_both_down_reports_every_scene(self):
        def generate(job, key, status):
            raise requests.ConnectionError("down")

        rows, _ = _run([A, B], generate, [{"i": i, "label": str(i), "scene": {}, "server": ""} for i in range(3)])
        self.assertEqual([r["i"] for r in rows], [0, 1, 2])
        self.assertTrue(all(not r["ok"] for r in rows))
        self.assertTrue(all(r["msg"] for r in rows))

    def test_generic_failure_retried_on_other_machine_then_reported(self):
        calls = []

        def generate(job, key, status):
            calls.append((job["i"], key))
            if job["i"] == 0:
                raise RuntimeError("bad prompt")
            return __file__

        rows, _ = _run([A, B], generate, [{"i": 0, "label": "0", "scene": {}, "server": ""},
                                          {"i": 1, "label": "1", "scene": {}, "server": ""}])
        tries0 = [k for i, k in calls if i == 0]
        self.assertEqual(len(tries0), 2)
        self.assertNotEqual(tries0[0], tries0[1])  # 第二次在另一台
        self.assertFalse(rows[0]["ok"])
        self.assertIn("bad prompt", rows[0]["msg"])
        self.assertEqual(len(rows[0]["tried"]), 2)
        self.assertTrue(rows[1]["ok"])

    def test_single_machine_up_retries_there(self):
        calls = []

        def generate(job, key, status):
            calls.append(key)
            if len(calls) == 1:
                raise RuntimeError("oom")
            return __file__

        rows, _ = _run([B], generate, [{"i": 0, "label": "0", "scene": {}, "server": ""}])
        self.assertEqual(calls, [B, B])
        self.assertTrue(rows[0]["ok"])

    def test_late_failure_after_other_machine_is_idle_goes_to_it(self):
        """2026-12-08h: 另一台已经把队列做空、在空等时，这台最后一场失败 → 换那台重试，不卡住、不丢。"""
        calls = []

        def generate(job, key, status):
            calls.append((job["i"], key))
            if job["i"] == 0 and sum(1 for i, _ in calls if i == 0) == 1:
                time.sleep(0.4)  # 另一台这时早已做完第二场、队列已关闭
                raise RuntimeError("oom")
            time.sleep(0.02)
            return __file__

        jobs = [{"i": 0, "label": "0", "scene": {}, "server": ""}, {"i": 1, "label": "1", "scene": {}, "server": ""}]
        rows, _ = _run([A, B], generate, jobs, timeout=8)
        self.assertEqual([r["i"] for r in rows], [0, 1])
        self.assertTrue(all(r["ok"] for r in rows), rows)
        tries0 = [k for i, k in calls if i == 0]
        self.assertEqual(len(tries0), 2)
        self.assertNotEqual(tries0[0], tries0[1])

    def test_late_unreachable_after_other_machine_is_idle_not_dropped(self):
        nonlocal_calls = []

        def generate(job, key, status):
            nonlocal_calls.append(job["i"])
            if job["i"] == 0 and nonlocal_calls.count(0) == 1:
                time.sleep(0.4)
                raise requests.ConnectionError("down")
            time.sleep(0.02)
            return __file__

        jobs = [{"i": 0, "label": "0", "scene": {}, "server": ""}, {"i": 1, "label": "1", "scene": {}, "server": ""}]
        rows, _ = _run([A, B], generate, jobs, timeout=8)
        self.assertEqual([r["i"] for r in rows], [0, 1])
        self.assertTrue(all(r["ok"] for r in rows), rows)


class ProbeTest(unittest.TestCase):
    def test_probe_uses_health_for_tela_and_queue_for_comfy(self):
        from utility import minimax_dual as mmd

        urls = []

        class R:
            def __init__(self, d):
                self.d = d

            def raise_for_status(self):
                pass

            def json(self):
                return self.d

        def fake_get(url, timeout=None):
            urls.append(url)
            if url.endswith("/health"):
                if "192.168.1.36" in url:
                    raise requests.ConnectionError("x")
                return R({"ok": True, "busy": None, "queued": 0})
            return R({"queue_running": [1], "queue_pending": []})

        with mock.patch.object(mmd.requests, "get", fake_get):
            t = mmd.probe_servers(mmd.dual_servers("minimax_tela"))
            c = mmd.probe_servers(mmd.dual_servers("minimax_5070ti"))
            k = mmd.pick_single_server("minimax_tela")
        # 2026-12-23: 三台 tela；假的 /health 只有 I12700（.36）连不上
        self.assertEqual(t, {"minimax_tela": 0, "minimax_tela_i12700": None, "minimax_tela_amd5600": 0})
        self.assertEqual(c, {"minimax_5070ti": 1, "minimax_5060": 1})
        self.assertEqual(k, "minimax_tela")
        self.assertTrue(any(u.endswith("/queue") for u in urls))


if __name__ == "__main__":
    unittest.main()
