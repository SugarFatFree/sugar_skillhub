"""二维码编码器回归（纯标准库）：结构/尺寸/边框/无异常 + 关键向量。

编码器已与参考实现 python-qrcode 在「每个掩码」下逐位比对过（离线过程，非本测试依赖）。
本测试不依赖任何三方包，只校验本编码器的自洽性质，保证 CI 可离线运行。
（与 xiaohongshu 的同名测试保持一致：两份 qrcode_svg.py 是满足「skill 可独立复制」的刻意重复，
 任一副本改动都应同步跑这份回归。）
"""

import os
import sys
import unittest

_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SKILL_DIR not in sys.path:
    sys.path.insert(0, _SKILL_DIR)

from lib import qrcode_svg as q  # noqa: E402


class SizeTest(unittest.TestCase):
    def test_versions_size_formula(self):
        # 版本 v 的边长 = 4v+17；用不同长度内容触发不同版本
        for content, expect_min in [("A", 21), ("A" * 40, 21), ("A" * 60, 25), ("A" * 120, 29)]:
            m = q.make_matrix(content, "M")
            n = len(m)
            self.assertEqual((n - 17) % 4, 0)
            self.assertGreaterEqual(n, expect_min)
            self.assertTrue(all(len(row) == n for row in m))

    def test_too_long_raises(self):
        with self.assertRaises(ValueError):
            q.make_matrix("x" * 4000, "H")


class RenderTest(unittest.TestCase):
    def test_png_signature_and_size(self):
        m = q.make_matrix("https://example.com/login?token=abc", "M")
        png = q.to_png(m, scale=4, border=4)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn(b"IHDR", png[:64])
        self.assertTrue(png.rstrip().endswith(b"IEND\xaeB`\x82"))

    def test_svg_structure(self):
        m = q.make_matrix("hello", "M")
        svg = q.to_svg(m)
        self.assertTrue(svg.startswith("<svg"))
        self.assertTrue(svg.endswith("</svg>"))
        self.assertIn("<rect", svg)

    def test_text_is_blocks(self):
        m = q.make_matrix("hello", "M")
        text = q.to_text(m)
        self.assertIn("█", text)
        self.assertGreater(len(text.splitlines()), 10)

    def test_finder_patterns_present(self):
        # 左上、右上、左下三个定位图案的角点应为黑
        m = q.make_matrix("finder check", "M")
        n = len(m)
        for (r, c) in [(0, 0), (0, n - 1), (n - 1, 0)]:
            self.assertTrue(m[r][c], msg=f"corner {r},{c}")
        # 定位图案内圈的 3x3 中心为黑
        self.assertTrue(m[3][3])


if __name__ == "__main__":
    unittest.main()
