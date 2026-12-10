"""小黑盒客户端的纯函数回归测试（不联网）：hkey 已知向量 + 解析逻辑。"""

import os
import sys
import unittest

_SCRIPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import heybox_client as hb  # noqa: E402


class HkeyTest(unittest.TestCase):
    """hkey 须与 JS 参考实现（yowiv08/heybox signature.js）逐字节一致。"""

    VECTORS = [
        ("/bbs/app/link/tree/", 1700000000, "ABCDEF0123456789ABCDEF0123456789", "V2V1Z67"),
        ("/bbs/app/api/general/search/v1/", 1700000001,
         "FEDCBA9876543210FEDCBA9876543210", "YYY1S12"),
        ("/game/get_game_prices/history/v2/", 1735689600,
         "0123456789ABCDEF0123456789ABCDEF", "Z11D061"),
    ]

    def test_vectors(self):
        for path, ts, nonce, expected in self.VECTORS:
            self.assertEqual(hb.hkey(path, ts, nonce), expected, msg=path)

    def test_path_normalization_irrelevant(self):
        ts, nonce = 1700000000, "ABCDEF0123456789ABCDEF0123456789"
        self.assertEqual(hb.hkey("/bbs/app/link/tree", ts, nonce),
                         hb.hkey("/bbs/app/link/tree/", ts, nonce))


class ExtractTest(unittest.TestCase):
    def test_extract_link_id(self):
        self.assertEqual(hb.extract_link_id("https://www.xiaoheihe.cn/app/bbs/link/123456"), "123456")
        self.assertEqual(
            hb.extract_link_id("https://api.xiaoheihe.cn/bbs/app/link/tree?link_id=789"), "789")
        self.assertIsNone(hb.extract_link_id("https://example.com/x"))


class ParseTest(unittest.TestCase):
    def test_block_images(self):
        raw = '[{"type":"img","url":"https://a/1.jpg"},{"type":"text","text":"x"}]'
        self.assertEqual(hb._block_images(raw), ["https://a/1.jpg"])

    def test_parse_post(self):
        payload = {
            "status": "ok",
            "result": {"link": {
                "title": "标题", "text": "正文内容",
                "item_list": [{"type": "img", "url": "https://cdn/1.jpg"}],
                "user": {"username": "作者"}, "up": 12, "comment_num": 3,
                "topics": [{"name": "游戏"}],
            }},
        }
        out = hb.parse_post(payload, "123")
        self.assertEqual(out["title"], "标题")
        self.assertEqual(out["images"], ["https://cdn/1.jpg"])
        self.assertEqual(out["author"], "作者")
        self.assertEqual(out["stats"]["like"], 12)

    def test_parse_search(self):
        payload = {"status": "ok", "result": {"items": [
            {"type": "game", "info": {"name": "游戏A", "steam_appid": 100,
                                      "game_type": "pc", "platform_infos": [{"key": "steam"}],
                                      "price": {"current": 50, "initial": 100, "discount": 50}}},
            {"type": "user", "info": {"name": "忽略"}},
        ]}}
        items = hb.parse_search(payload)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["steam_appid"], 100)
        self.assertEqual(items[0]["platforms"], ["steam"])


class LoginCookieTest(unittest.TestCase):
    """登录成功时 Cookie 由 Set-Cookie 下发为用户级会话（user_pkey / user_heybox_id），必须保留整条 jar。"""

    def test_cookies_from_headers(self):
        import os
        import sys
        _scripts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
        if _scripts not in sys.path:
            sys.path.insert(0, _scripts)
        import login
        jar = login._cookies_from_headers([
            "user_pkey=ABC__; Domain=.xiaoheihe.cn; Path=/; httponly",
            "user_heybox_id=82766611; Domain=.xiaoheihe.cn; Path=/",
        ])
        self.assertEqual(jar, {"user_pkey": "ABC__", "user_heybox_id": "82766611"})

    def test_extract_keeps_whole_jar(self):
        import os
        import sys
        _scripts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
        if _scripts not in sys.path:
            sys.path.insert(0, _scripts)
        import login
        payload = {"status": "ok", "result": {"account_detail": {"userid": "82766611"}},
                   "_cookies": {"user_pkey": "PK", "user_heybox_id": "82766611"}}
        c = login.extract_credentials(payload)
        self.assertEqual(c["user_pkey"], "PK")
        self.assertEqual(c["user_heybox_id"], "82766611")


class PermissionTest(unittest.TestCase):
    """permission 子命令的 logged_in 必须是稳定 bool（不能把用户 id 当返回值）。"""

    def _run(self, payload):
        import argparse
        orig = hb.http_get
        hb.http_get = lambda *a, **k: payload
        try:
            return hb.cmd_permission(argparse.Namespace(cookie="heybox_id=1", cookie_file=None))
        finally:
            hb.http_get = orig

    def test_logged_in_from_permissions(self):
        # permission 接口返回扁平权限对象；有写权限为 1 即已登录
        r = self._run({"post_comment_permission": 1, "bbs_upload_video_permission": 1,
                       "bbs_basic_permission": 0})
        self.assertIs(r["logged_in"], True)
        self.assertIn("post_comment_permission", r["permissions_granted"])

    def test_not_logged_in(self):
        r = self._run({"post_comment_permission": 0, "bbs_basic_permission": 0})
        self.assertIs(r["logged_in"], False)
        self.assertEqual(r["permissions_granted"], [])


if __name__ == "__main__":
    unittest.main()
