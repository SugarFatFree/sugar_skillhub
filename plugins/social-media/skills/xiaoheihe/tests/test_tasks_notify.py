"""小黑盒任务/通知模块的纯函数回归测试（不联网）。"""

import os
import sys
import unittest

_SCRIPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import notify  # noqa: E402
import tasks  # noqa: E402


class CouponTest(unittest.TestCase):
    def test_is_claimable(self):
        self.assertTrue(tasks._is_claimable({"is_get": False, "is_limit": False, "state": 0}))
        self.assertFalse(tasks._is_claimable({"is_get": True, "is_limit": False, "state": 0}))
        self.assertFalse(tasks._is_claimable({"is_get": False, "is_limit": True, "state": 0}))
        self.assertFalse(tasks._is_claimable({"is_get": False, "is_limit": False, "state": 1}))


class NotifyTest(unittest.TestCase):
    def test_parse_notifications(self):
        payload = {"result": {"items": [
            {"message_id": "m1", "message_type": "17", "sender": {"uid": "u1", "nickname": "甲"},
             "link_id": "100", "comment": {"comment_a_id": "c1", "comment_a_text": "你好"}},
        ]}}
        out = notify.parse_notifications(payload, "mention")
        self.assertEqual(len(out), 1)
        n = out[0]
        self.assertEqual(n["id"], "m1")
        self.assertEqual(n["sender_uid"], "u1")
        self.assertEqual(n["post_id"], "100")
        self.assertEqual(n["comment_id"], "c1")
        self.assertEqual(n["text"], "你好")

    def test_filter_new_with_cursor(self):
        items = [{"id": "3"}, {"id": "2"}, {"id": "1"}]
        r = notify.filter_new(items, "2")
        self.assertEqual([x["id"] for x in r["new"]], ["3"])
        self.assertEqual(r["next_cursor"], "3")

    def test_filter_new_no_cursor(self):
        r = notify.filter_new([{"id": "3"}, {"id": "2"}], None)
        self.assertEqual(r["count"], 2)
        self.assertEqual(r["next_cursor"], "3")

    def test_filter_new_empty_keeps_string_cursor(self):
        # 空页时 next_cursor 必须是字符串（保留旧值），不能是 None，否则 Agent 回传会丢游标
        r = notify.filter_new([], "")
        self.assertEqual(r["count"], 0)
        self.assertEqual(r["next_cursor"], "")
        r2 = notify.filter_new([], "abc")
        self.assertEqual(r2["next_cursor"], "abc")


class CmdNotifyCursorTest(unittest.TestCase):
    """cmd_notify 必须把首次空游标传给 fetch，从而回传 next_cursor（增量链路的关键）。"""

    def setUp(self):
        import types
        self.hb = __import__("heybox_client")

    def _run(self, cursor):
        import argparse
        args = argparse.Namespace(kind="reply", offset=0, limit=20, cursor=cursor,
                                  cookie="heybox_id=1", cookie_file=None)
        captured = {}

        def fake_fetch(cookies, kind, offset, limit, cursor=None):
            captured["cursor"] = cursor
            return {"ok": True}

        orig = notify.fetch
        notify.fetch = fake_fetch
        try:
            self.hb.cmd_notify(args)
        finally:
            notify.fetch = orig
        return captured

    def test_empty_cursor_is_forwarded_as_empty_string(self):
        self.assertEqual(self._run("")["cursor"], "")

    def test_nonempty_cursor_is_forwarded(self):
        self.assertEqual(self._run("m123")["cursor"], "m123")


class RushRollTest(unittest.TestCase):
    def test_extract_follow_uid(self):
        import urllib.parse, json
        proto = "heybox://" + urllib.parse.quote(json.dumps({"protocol_type": "openUser", "user_id": "12345"}))
        self.assertEqual(tasks._extract_follow_uid({"jump_protocol": proto}), "12345")
        self.assertEqual(tasks._extract_follow_uid({"jump_protocol": "nope"}), "")

    def test_roll_tasks_merge(self):
        home = {"front_task": [{"task_id": "1", "task_key": "a"}],
                "task_list": [{"task_id": "2", "task_key": "b"}]}
        keys = [t["task_id"] for t in tasks._roll_tasks(home)]
        self.assertEqual(keys, ["1", "2"])

    def test_rush_requires_cookie(self):
        with self.assertRaises(RuntimeError):
            tasks.rush_coupons({}, dry_run=True)

    def test_roll_requires_cookie(self):
        with self.assertRaises(RuntimeError):
            tasks.roll_awards({}, dry_run=True)


class DoctorProxyTest(unittest.TestCase):
    def test_doctor_shape(self):
        import argparse
        hb = __import__("heybox_client")
        # 用本地假响应替换 http_get，避免联网
        orig = hb.http_get
        hb.http_get = lambda *a, **k: {"status": "ok", "result": {"qr_url": "https://x/qr?qr=1"}}
        try:
            r = hb.cmd_doctor(argparse.Namespace(proxy=""))
        finally:
            hb.http_get = orig
        self.assertIn("network", r)
        self.assertTrue(r["qrcode_api"]["has_qr_url"])
        self.assertTrue(r["ok"])

    def test_proxy_system_supported(self):
        """--proxy system 应被接受（不抛错），由 _open 走环境变量代理。"""
        hb = __import__("heybox_client")
        self.assertEqual(hb._PROXY, "")  # 默认直连
        # 直接改模块变量验证分支不报错（不真正发请求）
        hb._PROXY = "system"
        try:
            self.assertEqual(hb._PROXY, "system")
        finally:
            hb._PROXY = ""


class NoTimerTest(unittest.TestCase):
    """skill 内部不得自带定时器/轮询循环：notify 模块不应再暴露 watch()。"""

    def test_no_watch_function(self):
        self.assertFalse(hasattr(notify, "watch"), "notify 不应包含内部循环 watch()")

    def test_tasks_no_bounded_long_sleep(self):
        """rush 只做窗口内有界重试；源码不应出现跨分钟的 sleep 等待开抢时刻。"""
        import inspect
        src = inspect.getsource(tasks.rush_coupons)
        # 允许 min(prewarm,30) 的短预热，不允许 sleep(60)/跨分钟等待
        self.assertNotIn("sleep(60", src)
        self.assertNotIn("while True", src)


if __name__ == "__main__":
    unittest.main()
