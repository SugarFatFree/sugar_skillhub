"""小红书写登录自检 permission 判定回归（不联网）。"""

import argparse
import os
import sys
import unittest

_SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_SKILL, "scripts"))
sys.path.insert(0, _SKILL)

import xhs_client as xc  # noqa: E402


class PermissionTest(unittest.TestCase):
    def _run(self, args_cookie, fake_payload=None, fake_exc=None):
        orig_session = xc.make_session

        class FakeSession:
            def self_info(self):
                if fake_exc is not None:
                    raise fake_exc
                return fake_payload

        xc.make_session = lambda a: FakeSession()
        try:
            return xc.cmd_permission(argparse.Namespace(cookie=args_cookie, cookie_file=None, proxy=""))
        finally:
            xc.make_session = orig_session

    def test_no_web_session(self):
        r = self._run("a1=onlyA1")  # 缺 web_session
        self.assertIs(r["logged_in"], False)
        self.assertIn("web_session", r["reason"])

    def test_logged_in_true(self):
        r = self._run("web_session=S", fake_payload={
            "success": True, "code": 0,
            "data": {"user_id": "u1", "nickname": "甲"}})
        self.assertIs(r["logged_in"], True)
        self.assertEqual(r["user_id"], "u1")
        self.assertEqual(r["nickname"], "甲")

    def test_guest_false(self):
        r = self._run("web_session=S", fake_payload={"success": False, "code": -101, "data": {}})
        self.assertIs(r["logged_in"], False)

    def test_risk_control(self):
        from lib.session import RiskControl
        r = self._run("web_session=S", fake_exc=RiskControl("461 风控"))
        self.assertIs(r["logged_in"], False)
        self.assertEqual(r["kind"], "risk_control")


if __name__ == "__main__":
    unittest.main()
