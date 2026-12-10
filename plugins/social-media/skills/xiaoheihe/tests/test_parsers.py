"""小黑盒新增解析器回归测试（不联网）。"""

import os
import sys
import unittest

_SCRIPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import heybox_client as hb  # noqa: E402


class FeedTest(unittest.TestCase):
    def test_parse_feed(self):
        payload = {"result": {"links": [
            {"linkid": 1, "title": "标题", "description": "内容", "userid": 99,
             "up": 5, "comment_num": 2, "thumbs": ["https://c/1.jpg"]},
        ]}}
        rows = hb.parse_feed(payload)
        self.assertEqual(rows[0]["link_id"], "1")
        self.assertEqual(rows[0]["author_id"], "99")
        self.assertEqual(rows[0]["cover"], "https://c/1.jpg")
        self.assertEqual(rows[0]["like"], 5)


class GameTest(unittest.TestCase):
    def test_parse_game_detail(self):
        payload = {"result": {
            "steam_appid": 100, "name": "游戏", "name_en": "Game", "game_type": "pc",
            "platforms_list": [{"name": "Steam"}], "score": 9.6, "score_desc": "神作",
            "is_free": False, "about_the_game": "简介", "image": "https://c/g.jpg",
            "price": {"current": "50", "initial": "100", "discount": 50},
            "common_tags": [{"name": "动作"}],
        }}
        g = hb.parse_game_detail(payload, 100)
        self.assertEqual(g["name"], "游戏")
        self.assertEqual(g["platforms"], ["Steam"])
        self.assertEqual(g["price"]["discount"], 50)
        self.assertEqual(g["tags"], ["动作"])


class TopicTest(unittest.TestCase):
    def test_parse_topic_catalog_nested(self):
        payload = {"result": {"topics_list": [
            {"topic_id": 1, "name": "Steam"},
            {"name": "组", "topics": [{"topic_id": 2, "name": "CS2"}]},
        ]}}
        topics = hb.parse_topic_catalog(payload)
        self.assertEqual(topics, [{"topic_id": "1", "name": "Steam"},
                                  {"topic_id": "2", "name": "CS2"}])


class WriteSignTest(unittest.TestCase):
    def test_build_write_rnd_shape(self):
        rnd = hb.build_write_rnd("ABC", "1700000000", "/bbs/app/comment/create")
        self.assertTrue(rnd.startswith("16:"))
        # base64url 无填充
        self.assertNotIn("=", rnd)

    def test_write_params_include_rnd(self):
        params = hb.write_params("/bbs/app/comment/create", {"heybox_id": "1"}, now=1700000000)
        self.assertIn("_rnd", params)
        self.assertIn("hkey", params)
        self.assertEqual(params["web_version"], "3.0")


class AesGcmTest(unittest.TestCase):
    """纯标准库 AES-256-GCM 的标准测试向量回归（NIST 风格：全 0 key/nonce）。"""

    def test_zero_vector(self):
        sys.path.insert(0, _SCRIPTS_DIR)
        import _aesgcm
        key = b"\x00" * 32
        iv = b"\x00" * 12
        ct, tag = _aesgcm.encrypt(key, iv, b"")
        # 空明文、空 AAD 的 GCM 标签（已知向量）
        self.assertEqual(tag.hex(), "530f8afbc74536b9a963b4f1c4cb738b")

    def test_roundtrip_with_reference(self):
        # 与 NIST 向量：AES-256-GCM, IV=000...0, 明文 16 字节全 0
        sys.path.insert(0, _SCRIPTS_DIR)
        import _aesgcm
        key = b"\x00" * 32
        iv = b"\x00" * 12
        ct, tag = _aesgcm.encrypt(key, iv, b"\x00" * 16)
        self.assertEqual(ct.hex(), "cea7403d4d606b6e074ec5d3baf39d18")


if __name__ == "__main__":
    unittest.main()
