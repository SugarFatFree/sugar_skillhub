"""browser_login 纯函数回归（不起真实浏览器）。"""

import os
import sys
import unittest

_SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import browser_login as bl  # noqa: E402


class PlatformTest(unittest.TestCase):
    def test_platforms_defined(self):
        self.assertIn("xhs", bl.PLATFORMS)
        self.assertIn("web_session", bl.PLATFORMS["xhs"]["need"])
        self.assertTrue(bl.PLATFORMS["xhs"]["config"].endswith(os.path.join("assets", "config.json")))


class CookieFilterTest(unittest.TestCase):
    def test_read_cookies_filters_domain(self):
        class FakeWS:
            def call(self, mid, method, params=None, timeout=15.0):
                return {"result": {"cookies": [
                    {"name": "a1", "value": "A", "domain": ".xiaohongshu.com"},
                    {"name": "web_session", "value": "S", "domain": ".xiaohongshu.com"},
                    {"name": "other", "value": "X", "domain": ".example.com"},
                ]}}

        out = bl.read_cookies(FakeWS(), ("xiaohongshu.com",))
        self.assertEqual(out, {"a1": "A", "web_session": "S"})


class GuardTest(unittest.TestCase):
    def test_no_display_guard(self):
        # 无 DISPLAY、非 attach 时应返回码 2（清晰报错），且不尝试启动浏览器
        saved = dict(os.environ)
        os.environ.pop("DISPLAY", None)
        os.environ.pop("WAYLAND_DISPLAY", None)
        try:
            rc = bl.main(["--platform", "xhs", "--port", "9999"])
        finally:
            os.environ.clear()
            os.environ.update(saved)
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
