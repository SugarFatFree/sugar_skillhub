"""小红书签名库的纯函数回归测试（不联网）：用参考实现的已知向量做字节级比对。"""

import os
import sys
import unittest

_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SKILL_DIR not in sys.path:
    sys.path.insert(0, _SKILL_DIR)

from lib import crypto  # noqa: E402
from lib import fingerprint as fpmod  # noqa: E402


class XsVectorTest(unittest.TestCase):
    """x-s 加密：固定随机数与时间，结果须与浏览器参考实现逐字节一致。"""

    def test_xs_post_matches_reference(self):
        seq = iter([0.123456789, 0.987654321])
        crypto.random.random = lambda: next(seq)
        crypto.time.time = lambda: 1700000000.123
        a1 = "1234567890abcdef1234567890abcdef1234567890abcdef"
        out = crypto.encrypt_xs(
            a1, 1700000000000, "/api/sns/web/v1/feed", None,
            {"source_note_id": "64f1a2b3c4d5e6f7a8b9c0d1",
             "image_formats": ["jpg", "webp", "avif"],
             "extra": {"need_body_topic": "1"}, "xsec_source": "pc_feed",
             "xsec_token": "ABC=="},
        )
        self.assertTrue(out.startswith("XYS_"))
        self.assertEqual(
            out,
            "XYS_2UQhPsHCH0c1PUhMHjIj2erjwjQhyoPTqBPT49pjHjIj2eHjwjQgynEDJ74AHjIj2ePjwjQTJdPIPAZlg9"
            "4aGLTlqf8Fwo8c/9F9yB8t4emk8rDFcAzdyL+awepn4n4x2bSoyFDUy0mI+FDF8Bzh2S4MnLTgGaTd4gSIag4Fa0Q"
            "o+9QfcAblabkaPMkDpBkecAQVzBplybzP/Szz89zC2dHFwr+g2DRBcDlOzBpD49kn87petF4EL/8ky7SaG9M6a/m"
            "sJemaJFzOynEePDE38/qEaDr62f+aP9SzNFzE+9YeaaRdc0peGApHc7WE4rzp8pQztM+lpBhRHjIj2ecjwjQ6Gf"
            "kSG7cjKc==",
        )


class Xxh32Test(unittest.TestCase):
    def test_known_vectors(self):
        # 与 xxhash 官方库一致
        self.assertEqual(fpmod.xxh32(b""), 46947589)
        self.assertEqual(fpmod.xxh32(b"a"), 1426945110)
        self.assertEqual(fpmod.xxh32(b"abc"), 852579327)


class MiscTest(unittest.TestCase):
    def test_b64_roundtrip_alphabet_length(self):
        self.assertEqual(len(crypto.BASE64_TABLE), 64)
        self.assertEqual(len(crypto.X3_BASE64_TABLE), 64)

    def test_rc4_known(self):
        # RC4("Key", "Plaintext") 标准测试向量
        out = crypto.rc4(b"Key", b"Plaintext")
        self.assertEqual(out.hex().upper(), "BBF316E8D940AF0AD3")

    def test_xrap_and_xb3_shapes(self):
        rap = crypto.encrypt_xrap_param(
            "https://edith.xiaohongshu.com/api/sns/web/v1/feed", {"a": 1})
        self.assertIsNotNone(rap)
        self.assertGreater(len(rap), 100)
        self.assertIsNone(crypto.encrypt_xrap_param("https://edith.xiaohongshu.com/api/sns/web/v1/unknown"))
        self.assertEqual(len(crypto.encrypt_xb3()), 16)


if __name__ == "__main__":
    unittest.main()
