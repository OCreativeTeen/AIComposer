"""双机调度：钉了机器的场只给那台；拆开的一段不换机器。2026-12-08g 起失败换另一台再试（动态队列见 test_minimax_dual_dynamic）。"""
import threading
import unittest

from utility.minimax_dual import DualRunner, choose_server, rotate_key


class RotateTest(unittest.TestCase):
    def test_next_scene_ignores_queue_depth(self):
        loads = {"minimax_5070ti": 4, "minimax_5060": 0}
        self.assertEqual(choose_server(loads, "minimax_5070ti"), "minimax_5060")
        self.assertEqual(choose_server(loads, "minimax_5060"), "minimax_5070ti")

    def test_offline_machine_is_skipped(self):
        loads = {"minimax_5070ti": None, "minimax_5060": 2}
        self.assertEqual(choose_server(loads, "minimax_5060"), "minimax_5060")
        self.assertEqual(choose_server(loads, ""), "minimax_5060")

    def test_scene_index_stays_in_order(self):
        servers = ["minimax_5070ti", "minimax_5060"]
        self.assertEqual(
            [rotate_key(servers, "minimax_5060", i) for i in range(4)],
            ["minimax_5070ti", "minimax_5060", "minimax_5070ti", "minimax_5060"],
        )


class RunnerTest(unittest.TestCase):
    def test_worker_does_not_take_the_other_machines_scene(self):
        servers = ["minimax_5070ti", "minimax_5060"]
        seen = []
        done = threading.Event()
        path = __file__

        def generate(job, key, status):
            self.assertEqual(key, job["server"])
            if key == servers[0]:
                threading.Event().wait(0.2)
            seen.append((job["i"], key))
            return path

        def post(fn):
            fn()

        runner = DualRunner(
            servers, generate, post,
            lambda scene, p, cb: cb(True, ""),
            lambda msg: None,
            lambda results: done.set(),
        )
        runner.start()
        for i in range(4):
            runner.add({"i": i, "label": str(i), "scene": {}, "server": servers[i % 2]})
        runner.close()
        self.assertTrue(done.wait(5), "双机工人没有收尾")
        self.assertEqual(sorted(seen), [(i, servers[i % 2]) for i in range(4)])

    def test_failure_retries_on_the_other_machine(self):  # 2026-12-08g: 失败换另一台再试
        servers = ["minimax_5070ti", "minimax_5060"]
        calls = []
        done = threading.Event()

        def generate(job, key, status):
            calls.append(key)
            if len(calls) == 1:
                raise RuntimeError("boom")
            return __file__

        runner = DualRunner(
            servers, generate, lambda fn: fn(),
            lambda scene, p, cb: cb(True, ""),
            lambda msg: None,
            lambda results: done.set(),
        )
        runner.start()
        runner.add({"i": 0, "label": "场", "scene": {}, "server": servers[0]})
        runner.close()
        self.assertTrue(done.wait(5))
        self.assertEqual(calls, [servers[0], servers[1]])

    def test_split_scene_is_not_imported_twice_or_retried(self):
        """同一场的几节在生成函数里导入完。调度不再导第二次，失败也不整场重来。"""
        servers = ["minimax_5070ti", "minimax_5060"]
        imports = []
        calls = []
        skipped = []
        done = threading.Event()
        results = {}

        def generate(job, key, status):
            calls.append(key)
            if job.get("split"):
                job["imported"] = True
                job["result_msg"] = "已导入（2 节，都在这台）"
                if job.get("boom"):
                    raise RuntimeError("boom")
            return __file__

        def finish(rows):
            results["rows"] = rows
            done.set()

        runner = DualRunner(
            servers, generate, lambda fn: fn(),
            lambda scene, p, cb: imports.append(p) or cb(True, ""),
            lambda msg: None, finish,
        )
        runner.start()
        runner.add({
            "i": 0, "label": "第1场", "scene": {}, "server": servers[0],
            "split": True, "no_retry": True, "boom": True, "next_started": True,
            "on_skip": lambda: skipped.append("skip"),
        })
        runner.add({"i": 1, "label": "第2场", "scene": {}, "server": servers[1], "split": True, "no_retry": True})
        runner.close()
        self.assertTrue(done.wait(5))
        self.assertEqual(calls, [servers[0], servers[1]])
        self.assertEqual(imports, [])
        self.assertEqual(skipped, [])
        by_i = {r["i"]: r for r in results["rows"]}
        self.assertFalse(by_i[0]["ok"])
        self.assertTrue(by_i[1]["ok"])
        self.assertIn("2 节", by_i[1]["msg"])


if __name__ == "__main__":
    unittest.main()
