"""启动自检：两台机器的 ping 和 tela 报告。"""
import unittest
from unittest import mock

from utility.minimax_check import check_minimax_machines, minimax_machines, parse_ping


class ParsePingTest(unittest.TestCase):
    def test_chinese_and_english_times(self):
        self.assertEqual(parse_ping(0, "来自 192.168.1.36 的回复: 字节=32 时间=1ms TTL=128"), (True, 1))
        self.assertEqual(parse_ping(0, "Reply from 192.168.1.36: time<1ms"), (True, 1))
        self.assertEqual(parse_ping(1, "请求超时。"), (False, None))


class MachineListTest(unittest.TestCase):
    def test_two_hosts_from_config(self):
        rows = minimax_machines()
        self.assertEqual([row["name"] for row in rows], ["I12700", "asus-ai"])
        self.assertEqual([row["host"] for row in rows], ["192.168.1.36", "192.168.1.185"])
        self.assertTrue(all(row["tela_url"] and row["comfy_url"] for row in rows))


class ReportTest(unittest.TestCase):
    def test_a_dead_machine_is_not_ready(self):
        specs = [
            {"name": "I12700", "host": "192.168.1.36", "tela_url": "http://a", "comfy_url": "http://a"},
            {"name": "asus-ai", "host": "192.168.1.185", "tela_url": "http://b", "comfy_url": "http://b"},
        ]

        def ping(host, timeout_ms=1000):
            return (host.endswith("36"), 1 if host.endswith("36") else None)

        def tela(url, timeout=3):
            if url == "http://a":
                return {"ok": True, "busy": "tj1", "queued": 0, "gpu_free_mb": 642}
            return None

        with mock.patch("utility.minimax_check.minimax_machines", return_value=specs), \
                mock.patch("utility.minimax_check.ping_host", side_effect=ping), \
                mock.patch("utility.minimax_check.tela_health", side_effect=tela), \
                mock.patch("utility.minimax_check.comfy_queue_load", return_value=None):
            report = check_minimax_machines()
        self.assertFalse(report["ready"])
        self.assertIn("asus-ai", report["summary"])
        by_name = {row["name"]: row for row in report["machines"]}
        self.assertTrue(by_name["I12700"]["ok"])
        self.assertIn("正在生成 tj1", by_name["I12700"]["tela"])
        self.assertFalse(by_name["asus-ai"]["ping_ok"])
        self.assertEqual(by_name["asus-ai"]["tela"], "连不上")

    def test_both_up_is_ready_even_if_one_tela_is_busy(self):
        specs = [
            {"name": "I12700", "host": "192.168.1.36", "tela_url": "http://a", "comfy_url": "http://a"},
            {"name": "asus-ai", "host": "192.168.1.185", "tela_url": "http://b", "comfy_url": "http://b"},
        ]
        with mock.patch("utility.minimax_check.minimax_machines", return_value=specs), \
                mock.patch("utility.minimax_check.ping_host", return_value=(True, 2)), \
                mock.patch("utility.minimax_check.tela_health", return_value={"ok": True, "busy": "", "queued": 0, "gpu_free_mb": 8000}), \
                mock.patch("utility.minimax_check.comfy_queue_load", return_value=0):
            report = check_minimax_machines()
        self.assertTrue(report["ready"])
        self.assertIn("可以继续", report["summary"])
        self.assertTrue(all(row["tela"] == "空闲，排队 0，空闲显存 8000 MB" for row in report["machines"]))


if __name__ == "__main__":
    unittest.main()
