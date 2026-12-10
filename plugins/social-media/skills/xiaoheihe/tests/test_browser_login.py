"""heybox browser_login 纯函数回归（不起真实浏览器）。"""

import os
import sys
import unittest

_SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import browser_login as bl  # noqa: E402


class PlatformTest(unittest.TestCase):
    def test_heybox_platform(self):
        self.assertIn("heybox", bl.PLATFORMS)
        self.assertIn("pkey", bl.PLATFORMS["heybox"]["need"])


class CookieFilterTest(unittest.TestCase):
    def test_filter(self):
        class FakeWS:
            def call(self, mid, method, params=None, timeout=15.0):
                return {"result": {"cookies": [
                    {"name": "pkey", "value": "P", "domain": ".xiaoheihe.cn"},
                    {"name": "ignored", "value": "Z", "domain": ".other.com"},
                ]}}

        self.assertEqual(bl.read_cookies(FakeWS(), ("xiaoheihe.cn",)), {"pkey": "P"})


if __name__ == "__main__":
    unittest.main()
