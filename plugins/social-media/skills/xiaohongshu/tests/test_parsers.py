"""小红书新增解析器回归测试（不联网）。"""

import os
import sys
import unittest

_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SKILL_DIR not in sys.path:
    sys.path.insert(0, _SKILL_DIR)

from lib import parse  # noqa: E402


class HomefeedTest(unittest.TestCase):
    def test_parse_homefeed(self):
        payload = {"data": {"items": [
            {"id": "n1", "xsec_token": "tk", "note_card": {
                "display_title": "标题", "type": "normal",
                "user": {"nickname": "作者", "user_id": "u1"},
                "interact_info": {"liked_count": "88"},
                "cover": {"url_default": "https://c/1.jpg"},
            }},
        ], "cursor_score": "abc"}}
        out = parse.parse_homefeed(payload)
        self.assertEqual(out["cursor_score"], "abc")
        n = out["notes"][0]
        self.assertEqual(n["note_id"], "n1")
        self.assertEqual(n["author"], "作者")
        self.assertEqual(n["liked_count"], "88")


class CategoryTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(parse.normalize_category("美食"), "homefeed.food_v3")
        self.assertEqual(parse.normalize_category(""), "homefeed_recommend")
        self.assertEqual(parse.normalize_category("homefeed.gaming_v3"), "homefeed.gaming_v3")


class SubCommentsTest(unittest.TestCase):
    def test_parse(self):
        payload = {"data": {"comments": [
            {"id": "c1", "content": "子评论", "user_info": {"nickname": "甲"}, "like_count": "3"},
        ], "cursor": "x", "has_more": True}}
        out = parse.parse_sub_comments(payload)
        self.assertEqual(out["sub_comments"][0]["comment_id"], "c1")
        self.assertTrue(out["has_more"])


if __name__ == "__main__":
    unittest.main()
