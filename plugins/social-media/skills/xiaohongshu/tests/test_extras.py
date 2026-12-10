"""小红书新增函数（短链/去水印/阅读上报元信息）回归测试（不联网）。"""

import os
import sys
import unittest

_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SKILL_DIR not in sys.path:
    sys.path.insert(0, _SKILL_DIR)

from lib import parse  # noqa: E402
from lib.session import XhsSession  # noqa: E402


class WatermarkTest(unittest.TestCase):
    def test_nowatermark(self):
        u = "https://sns-webpic-qc.xhscdn.com/abc/xyz!nd_dft_wlteh_webp_3?x=1"
        self.assertEqual(parse.nowatermark_image(u),
                         "https://sns-webpic-qc.xhscdn.com/abc/xyz")
        self.assertEqual(parse.nowatermark_image(""), "")
        self.assertEqual(parse.nowatermark_image("https://a/b.jpg"), "https://a/b.jpg")


class ShortLinkTest(unittest.TestCase):
    def test_detect(self):
        self.assertTrue(parse.is_short_link("看 http://xhslink.com/a/AbCd 好"))
        self.assertTrue(parse.is_short_link("https://xhslink.cn/x/y"))
        self.assertFalse(parse.is_short_link("https://www.xiaohongshu.com/explore/123"))
        self.assertEqual(parse.extract_short_link("xx http://xhslink.com/a/AbCd yy"),
                         "http://xhslink.com/a/AbCd")


class MetricsMethodTest(unittest.TestCase):
    def test_session_has_metrics(self):
        self.assertTrue(hasattr(XhsSession, "metrics_report"))
        self.assertTrue(hasattr(XhsSession, "note_meta"))


class NoTimerTest(unittest.TestCase):
    def test_session_no_background_loop(self):
        import inspect
        src = inspect.getsource(XhsSession)
        self.assertNotIn("while True", src)


if __name__ == "__main__":
    unittest.main()
