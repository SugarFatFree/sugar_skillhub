#!/usr/bin/env python3
"""
set_cookie.py — 用登录 Cookie 写入 assets/config.json，并现场验证是否有效。

用法：
  python3 scripts/set_cookie.py --cookie "a1=...; web_session=..."
  python3 scripts/set_cookie.py --web-session "<web_session 的值>"    # 仅给 web_session，脚本补 a1
  echo "a1=...; web_session=..." | python3 scripts/set_cookie.py --stdin

会调用 /api/sns/web/v2/user/me 实测返回；logged_in=true 才落盘（--force 可强制保存）。
"""

from __future__ import annotations

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from lib import login as xlogin  # noqa: E402
from lib.session import XhsSession  # noqa: E402


def parse_cookie(raw: str) -> dict:
    out = {}
    for part in (raw or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            k = k.strip()
            if k:
                out[k] = v.strip()
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="写入并验证小红书登录 Cookie")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--cookie", help="完整 Cookie 字符串（a1 / web_session 等）")
    g.add_argument("--web-session", dest="web_session", help="仅 web_session 的值")
    g.add_argument("--stdin", action="store_true", help="从标准输入读取 Cookie 字符串")
    ap.add_argument("--proxy", default="", help="代理：http://host:port 或 system")
    ap.add_argument("--config", help="写入的 config.json 路径（默认 assets/config.json）")
    ap.add_argument("--force", action="store_true", help="校验失败也保存")
    args = ap.parse_args(argv)

    if args.stdin:
        cookies = parse_cookie(sys.stdin.read())
    elif args.web_session:
        cookies = {"web_session": args.web_session.strip()}
    else:
        cookies = parse_cookie(args.cookie)
    if not cookies.get("web_session"):
        print('{"ok": false, "error": "缺少 web_session（小红书登录态核心字段）"}', file=sys.stderr)
        return 2

    session = XhsSession(cookies=cookies, proxy=(args.proxy or "")).init()
    ok = False
    info = {}
    try:
        resp = session.self_info()
        data = (resp.get("data") or {}) if isinstance(resp, dict) else {}
        info = {"user_id": data.get("user_id") or data.get("userid"),
                "nickname": data.get("nickname") or data.get("nick_name")}
        ok = bool(data.get("user_id") or data.get("nickname"))
    except Exception as exc:
        info = {"error": f"{type(exc).__name__}: {exc}"}

    path = args.config or os.path.join(_ROOT, "assets", "config.json")
    if ok or args.force:
        # 合并 a1（若来自浏览器 Cookie 会一并带上；否则用 session 已生成的 a1）
        merged = dict(session.cookies)
        merged.update(cookies)
        xlogin.save_cookies(merged, path)
    import json
    print(json.dumps({"ok": ok, "saved": ok or args.force, "config": path, "info": info},
                     ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
