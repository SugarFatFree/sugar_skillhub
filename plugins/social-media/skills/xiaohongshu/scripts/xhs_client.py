#!/usr/bin/env python3
"""
xhs_client.py — 小红书（XiaohongShu）Web 接口命令行客户端。

纯 Python 标准库实现（urllib / hashlib / json），请求签名（x-s / x-s-common /
x-rap-param 等）见 lib/crypto.py。零 pip 依赖即可采集搜索、笔记详情、评论、用户笔记。

退出码：0 = 成功；1 = 业务/网络失败；2 = 用法错误。

⚠️ 合规提示：小红书风控严格（461/471），机房 IP / 高频请求极易触发人机验证。
请遵守平台条款，控制频率；需要稳定采集时绑定登录 Cookie 并配合代理。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

# 允许脚本在 skill 目录内直接 import lib/
_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SKILL_DIR not in sys.path:
    sys.path.insert(0, _SKILL_DIR)

from lib import parse as xparse  # noqa: E402
from lib.session import (  # noqa: E402
    LoginExpired, NeedVerify, RiskControl, XhsError, XhsSession,
)


def load_cookies(args: argparse.Namespace) -> Dict[str, str]:
    """按优先级读取 Cookie：--cookie > --cookie-file > assets/config.json。"""
    if getattr(args, "cookie", None):
        return _parse_cookie_string(args.cookie)
    path = getattr(args, "cookie_file", None) or _default_config_path()
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            raw = data.get("cookie") or data.get("cookies") or ""
            if isinstance(raw, dict):
                return {str(k): str(v) for k, v in raw.items()}
            return _parse_cookie_string(str(raw))
        except (OSError, ValueError):
            return {}
    return {}


def _parse_cookie_string(raw: str) -> Dict[str, str]:
    cookies: Dict[str, str] = {}
    for pair in (raw or "").split(";"):
        if "=" in pair:
            k, v = pair.split("=", 1)
            k = k.strip()
            if k:
                cookies[k] = v.strip()
    return cookies


def _default_config_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "assets", "config.json")


def make_session(args: argparse.Namespace) -> XhsSession:
    cookies = load_cookies(args)
    session = XhsSession(cookies=cookies, proxy=getattr(args, "proxy", "") or "")
    return session.init()


# ── 子命令 ──────────────────────────────────────────────────────────────────


def cmd_search(args: argparse.Namespace) -> Dict[str, Any]:
    session = make_session(args)
    payload = session.search_notes(args.keyword, page=args.page, page_size=args.page_size,
                                   sort=args.sort, note_type=args.note_type)
    notes = xparse.parse_search(payload)
    return {"keyword": args.keyword, "count": len(notes), "notes": notes}


def cmd_note(args: argparse.Namespace) -> Dict[str, Any]:
    note_id, token = args.note_id, args.xsec_token
    if args.url:
        ref = xparse.extract_note_ref(args.url)
        note_id = note_id or ref.get("note_id")
        token = token or ref.get("xsec_token")
    if not note_id:
        raise RuntimeError("请提供 --note-id 或含笔记 ID 的分享链接 --url")
    if not token:
        raise RuntimeError("缺少 xsec_token：请从完整分享链接中提供（--xsec-token 或 --url）")
    session = make_session(args)
    payload = session.note_detail(note_id, token)
    return xparse.parse_note(payload)


def cmd_comments(args: argparse.Namespace) -> Dict[str, Any]:
    if not args.note_id or not args.xsec_token:
        raise RuntimeError("评论接口需要 --note-id 与 --xsec-token")
    session = make_session(args)
    payload = session.comments(args.note_id, args.xsec_token, cursor=args.cursor)
    return {"note_id": args.note_id, **xparse.parse_comments(payload)}


def cmd_user_notes(args: argparse.Namespace) -> Dict[str, Any]:
    if not args.user_id:
        raise RuntimeError("请提供 --user-id")
    session = make_session(args)
    payload = session.user_notes(args.user_id, num=args.num, cursor=args.cursor)
    return {"user_id": args.user_id, **xparse.parse_user_notes(payload)}


def cmd_me(args: argparse.Namespace) -> Dict[str, Any]:
    session = make_session(args)
    payload = session.self_info()
    data = payload.get("data") or payload.get("result") or {}
    return {"logged_in": bool(data), "info": data}


def cmd_permission(args: argparse.Namespace) -> Dict[str, Any]:
    """登录自检：用当前 Cookie 调 /v2/user/me，判定登录态并回显昵称/uid。

    - 已登录：success=true 且 data 含 user_id/nickname → logged_in: true。
    - 游客/失效：code -101「无登录信息」或空 data → logged_in: false。
    - 风控（461/471/300012）：抛出 need_verify/risk_control，说明本机 IP 被拦，与登录态无关。
    """
    cookies = load_cookies(args)
    if not cookies.get("web_session"):
        return {"logged_in": False, "reason": "未提供 web_session（先扫码/browser-login/set_cookie）"}
    session = make_session(args)
    try:
        payload = session.self_info()
    except (NeedVerify, RiskControl) as exc:
        return {"logged_in": False, "kind": "risk_control", "reason": str(exc)}
    except LoginExpired as exc:
        return {"logged_in": False, "kind": "login_expired", "reason": str(exc)}
    except (XhsError, RuntimeError) as exc:
        return {"logged_in": False, "reason": str(exc)}
    data = (payload.get("data") or payload.get("result") or {}) if isinstance(payload, dict) else {}
    ok = bool(isinstance(payload, dict) and payload.get("success") is True
              and isinstance(data, dict) and (data.get("user_id") or data.get("userid") or data.get("nickname")))
    return {"logged_in": ok,
            "user_id": data.get("user_id") or data.get("userid") if isinstance(data, dict) else None,
            "nickname": data.get("nickname") or data.get("nick_name") if isinstance(data, dict) else None,
            "code": payload.get("code") if isinstance(payload, dict) else None}


def cmd_homefeed(args: argparse.Namespace) -> Dict[str, Any]:
    session = make_session(args)
    payload = session.homefeed(xparse.normalize_category(args.category),
                               cursor_score=args.cursor_score, note_index=args.note_index)
    return xparse.parse_homefeed(payload)


def cmd_sub_comments(args: argparse.Namespace) -> Dict[str, Any]:
    session = make_session(args)
    payload = session.sub_comments(args.note_id, args.comment_id, num=args.num, cursor=args.cursor)
    return {"note_id": args.note_id, "comment_id": args.comment_id, **xparse.parse_sub_comments(payload)}


def _require_login(args: argparse.Namespace) -> None:
    if not load_cookies(args).get("web_session"):
        raise RuntimeError("该操作需要登录 Cookie（至少含 a1、web_session），请用 --cookie 或 assets/config.json 提供")


def cmd_like(args: argparse.Namespace) -> Dict[str, Any]:
    _require_login(args)
    make_session(args).like_note(args.note_id)
    return {"note_id": args.note_id, "liked": True}


def cmd_follow(args: argparse.Namespace) -> Dict[str, Any]:
    _require_login(args)
    make_session(args).follow_user(args.user_id)
    return {"user_id": args.user_id, "followed": True}


def cmd_comment_create(args: argparse.Namespace) -> Dict[str, Any]:
    _require_login(args)
    session = make_session(args)
    if args.reply_comment_id:
        payload = session.reply_comment(args.note_id, args.reply_comment_id, args.text)
        return {"note_id": args.note_id, "reply_to": args.reply_comment_id, "ok": True,
                "result": payload.get("data") if isinstance(payload, dict) else None}
    payload = session.create_comment(args.note_id, args.text)
    return {"note_id": args.note_id, "ok": True,
            "result": payload.get("data") if isinstance(payload, dict) else None}


def cmd_comment_delete(args: argparse.Namespace) -> Dict[str, Any]:
    _require_login(args)
    make_session(args).delete_comment(args.note_id, args.comment_id)
    return {"note_id": args.note_id, "comment_id": args.comment_id, "deleted": True}


def cmd_comment_like(args: argparse.Namespace) -> Dict[str, Any]:
    _require_login(args)
    make_session(args).like_comment(args.note_id, args.comment_id, undo=args.undo)
    return {"note_id": args.note_id, "comment_id": args.comment_id, "undo": args.undo}


def cmd_expand(args: argparse.Namespace) -> Dict[str, Any]:
    """展开 xhslink 短链并解析出 note_id / xsec_token（跟随重定向）。"""
    import urllib.request
    url = args.url
    short = xparse.extract_short_link(url) or url
    final = short
    if xparse.is_short_link(short):
        req = urllib.request.Request(short, headers={"User-Agent": "Mozilla/5.0"}, method="GET")
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=20) as resp:
                final = resp.geturl()
        except Exception as exc:
            raise RuntimeError(f"短链展开失败: {exc}") from exc
    ref = xparse.extract_note_ref(final)
    return {"input": url, "expanded": final, **ref}


def cmd_note_nowm(args: argparse.Namespace) -> Dict[str, Any]:
    """笔记详情 + 图片去水印（补充 nowatermark_images 字段）。"""
    data = cmd_note(args)
    data["nowatermark_images"] = [xparse.nowatermark_image(u) for u in data.get("images", [])]
    return data


def cmd_metrics(args: argparse.Namespace) -> Dict[str, Any]:
    """阅读上报（enter/exit）：需登录；用于给笔记增加阅读量（营销向）。"""
    _require_login(args)
    import time
    import uuid
    session = make_session(args)
    meta = session.note_meta(args.note_id, args.xsec_token)
    me = session.self_info()
    viewer_id = ((me.get("data") or {}) if isinstance(me, dict) else {}).get("user_id") or args.viewer_id
    if not viewer_id:
        raise RuntimeError("拿不到当前用户 id，可用 --viewer-id 指定")
    rid = str(uuid.uuid4())
    session.metrics_report(args.note_id, meta["note_type"], rid, viewer_id,
                           meta["author_id"], enter=True)
    if args.exit_after:
        time.sleep(args.exit_after)
        session.metrics_report(args.note_id, meta["note_type"], rid, viewer_id,
                               meta["author_id"], enter=False)
    return {"note_id": args.note_id, "reported": True, "author_id": meta["author_id"]}


def cmd_login_phone_app(args: argparse.Namespace) -> Dict[str, Any]:
    """手机号登录（App 协议）：send-code → check-code → (需 mobile_token 的 login)。"""
    from lib import session as xs
    session = make_session(args)
    if args.send_code_only:
        return {"sent": True, "result": xs.app_send_code(session, args.phone, zone=args.zone)}
    if not args.code:
        raise RuntimeError("缺少 --code：先加 --send-code-only 发码，再带 --code <验证码> 校验登录")
    # 校验验证码
    check = xs.app_check_code(session, args.phone, args.code, zone=args.zone)
    d = (check.get("data") or {}) if isinstance(check, dict) else {}
    token = d.get("token") or d.get("mobile_token")
    if not token:
        raise RuntimeError(f"校验验证码未返回 mobile_token: {json.dumps(check, ensure_ascii=False)[:200]}")
    # 完成登录（App 端 v4）
    resp = session.request("POST", "/api/sns/v4/user/login/code",
                           data={"mobile_token": token, "zone": args.zone, "phone": args.phone,
                                 "type": "login", "after_register": "1", "source": "android"})
    cookies = dict(session.cookies)
    saved = False
    path = None
    if cookies.get("web_session") or cookies.get("a1"):
        from lib import login as xlogin
        path = _default_config_path()
        xlogin.save_cookies(cookies, path)
        saved = True
    return {"ok": bool(resp.get("success") or resp.get("code") == 0), "saved": saved, "config": path}


def cmd_browser_login(args: argparse.Namespace) -> Dict[str, Any]:
    """打开真实浏览器（桌面）供人工登录，登录后自动读 Cookie 并保存并验证。"""
    import browser_login
    argv = ["--platform", "xhs", "--port", str(args.port), "--timeout", str(args.timeout)]
    if args.chrome:
        argv += ["--chrome", args.chrome]
    if args.profile:
        argv += ["--profile", args.profile]
    if args.headless:
        argv += ["--headless"]
    rc = browser_login.main(argv)
    return {"ok": rc == 0, "config": browser_login.PLATFORMS["xhs"]["config"]}


def cmd_doctor(args: argparse.Namespace) -> Dict[str, Any]:
    """网络/接口自检（小红书 461/300012/连接重置时先跑它）。"""
    import urllib.error
    import urllib.request
    checks: List[Dict[str, Any]] = []
    # 走与请求相同的路径探测（--proxy 非空时经代理，否则直连）
    session_probe = make_session(args)
    for host in ("edith.xiaohongshu.com", "www.xiaohongshu.com"):
        entry: Dict[str, Any] = {"target": f"{host}:443"}
        try:
            t0 = __import__("time").time()
            req = urllib.request.Request(f"https://{host}/", method="HEAD",
                                         headers={"User-Agent": "Mozilla/5.0"})
            try:
                with session_probe._urlopen(req):
                    pass
            except urllib.error.HTTPError as he:
                entry_note = f"HTTP {he.code}"
                entry.update(ok=True, ms=int((__import__("time").time() - t0) * 1000), note=entry_note)
                checks.append(entry)
                continue
            entry.update(ok=True, ms=int((__import__("time").time() - t0) * 1000))
        except urllib.error.URLError as exc:
            entry.update(ok=False, error=f"网络错误: {exc.reason}")
        except Exception as exc:
            entry.update(ok=False, error=f"{type(exc).__name__}: {exc}")
        checks.append(entry)
    api: Dict[str, Any] = {}
    try:
        session = make_session(args)
        resp = session.request("POST", "/api/sns/web/v1/login/qrcode/create", data={"qr_type": 1})
        d = (resp.get("data") or {}) if isinstance(resp, dict) else {}
        api = {"ok": bool(d.get("url")), "code": resp.get("code") if isinstance(resp, dict) else None,
               "msg": resp.get("msg") if isinstance(resp, dict) else None, "has_qr": bool(d.get("url"))}
    except Exception as exc:
        api = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    all_ok = all(c["ok"] for c in checks) and api.get("ok")
    advice = []
    if not all_ok:
        advice.append("网络不通/重置/300012：优先 `--proxy system` 或 `--proxy http://host:port`；机房 IP 常被小红书风控。")
        advice.append("可先 `curl -I https://edith.xiaohongshu.com/` 验证连通性；住宅代理/本机网络通常可解决。")
    return {"ok": all_ok, "network": checks, "qrcode_api": api, "advice": advice}


def cmd_login_qr(args: argparse.Namespace) -> Dict[str, Any]:
    """扫码登录：输出二维码；--wait 时轮询并在成功后保存 Cookie。"""
    from lib import login as xlogin
    session = make_session(args)
    info = xlogin.start_qr(session)
    xlogin.render_qr(info["qr_content"], args.fmt)
    if not args.wait:
        return {"status": "waiting", **info,
                "hint": "用小红书 App 扫码；加 --wait 可自动轮询并在成功后保存 Cookie"}
    deadline = __import__("time").time() + args.timeout
    last = None
    while __import__("time").time() < deadline:
        state = xlogin.poll_qr(session, info["qr_id"], info["code"])
        if state != last:
            print(f"[登录状态] {state}", file=sys.stderr)
            last = state
        if state == "success":
            cookies = xlogin.login_cookies(session)
            path = _default_config_path()
            xlogin.save_cookies(cookies, path)
            return {"status": "success", "saved": True, "config": path,
                    "cookies_keys": sorted(cookies)}
        if state in ("expired", "cancelled"):
            return {"status": state, "saved": False}
        __import__("time").sleep(args.interval)
    return {"status": "timeout", "saved": False}


def cmd_login_send_code(args: argparse.Namespace) -> Dict[str, Any]:
    """手机号登录 · 第一步：发送短信验证码。"""
    from lib import login as xlogin
    payload = xlogin.send_code(make_session(args), args.phone, zone=args.zone)
    return {"phone": args.phone, "sent": True,
            "result": payload.get("data") if isinstance(payload, dict) else None}


def cmd_login_code(args: argparse.Namespace) -> Dict[str, Any]:
    """手机号登录 · 第二步：提交验证码换取登录 Cookie 并保存。"""
    from lib import login as xlogin
    session = make_session(args)
    payload = xlogin.login_with_code(session, args.phone, args.code, zone=args.zone)
    cookies = xlogin.login_cookies(session)
    saved = False
    path = None
    if cookies:
        path = _default_config_path()
        xlogin.save_cookies(cookies, path)
        saved = True
    return {"status": "success" if cookies else "unknown", "saved": saved, "config": path,
            "cookies_keys": sorted(cookies),
            "result": payload.get("data") if isinstance(payload, dict) else None}


# ── CLI ─────────────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xhs_client.py",
        description="小红书 Web 接口客户端（纯标准库，零依赖）",
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--plain", action="store_true", default=argparse.SUPPRESS, help="简洁人读输出")
    common.add_argument("--cookie", default=argparse.SUPPRESS, help="Cookie 字符串（含 a1 / web_session）")
    common.add_argument("--cookie-file", dest="cookie_file", default=argparse.SUPPRESS,
                        help="含 cookie / cookies 字段的 JSON 文件")
    common.add_argument("--proxy", default=argparse.SUPPRESS,
                        help="代理：http://host:port，或 system 用环境变量代理")

    parser.add_argument("--plain", action="store_true", help="简洁人读输出")
    parser.add_argument("--cookie", help="Cookie 字符串（含 a1 / web_session）")
    parser.add_argument("--cookie-file", help="含 cookie / cookies 字段的 JSON 文件")
    parser.add_argument("--proxy", default="", help="代理：http://host:port，或 system 用环境变量代理")
    sub = parser.add_subparsers(dest="command", required=True)
    _orig_add = sub.add_parser

    def _add(name, **kw):
        return _orig_add(name, parents=[common], **kw)

    p = _add("search", help="搜索笔记")
    p.add_argument("keyword")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--page-size", dest="page_size", type=int, default=20)
    p.add_argument("--sort", default="general", choices=["general", "time_descending", "popularity_descending"])
    p.add_argument("--note-type", dest="note_type", type=int, default=0, help="0=全部 1=视频 2=图文")
    p.set_defaults(func=cmd_search)

    p = _add("note", help="笔记详情")
    p.add_argument("--note-id", dest="note_id", default="")
    p.add_argument("--xsec-token", dest="xsec_token", default="")
    p.add_argument("--url", help="完整分享链接（自动解析 note_id 与 xsec_token）")
    p.set_defaults(func=cmd_note)

    p = _add("comments", help="笔记评论")
    p.add_argument("--note-id", dest="note_id", required=True)
    p.add_argument("--xsec-token", dest="xsec_token", required=True)
    p.add_argument("--cursor", default="")
    p.set_defaults(func=cmd_comments)

    p = _add("user-notes", help="用户发布的笔记")
    p.add_argument("--user-id", dest="user_id", required=True)
    p.add_argument("--num", type=int, default=30)
    p.add_argument("--cursor", default="")
    p.set_defaults(func=cmd_user_notes)

    p = _add("me", help="当前登录用户信息")
    p.set_defaults(func=cmd_me)

    p = _add("permission", help="登录自检：校验当前 Cookie 是否登录有效（回显昵称/uid）")
    p.set_defaults(func=cmd_permission)

    p = _add("homefeed", help="首页推荐流")
    p.add_argument("--category", default="推荐", help="推荐/穿搭/美食/彩妆/影视/职场/情感/家居/游戏/旅行/健身")
    p.add_argument("--cursor-score", dest="cursor_score", default="")
    p.add_argument("--note-index", dest="note_index", type=int, default=0)
    p.set_defaults(func=cmd_homefeed)

    p = _add("sub-comments", help="子评论")
    p.add_argument("--note-id", dest="note_id", required=True)
    p.add_argument("--comment-id", dest="comment_id", required=True, help="父评论 id")
    p.add_argument("--num", type=int, default=30)
    p.add_argument("--cursor", default="")
    p.set_defaults(func=cmd_sub_comments)

    p = _add("like", help="点赞笔记（需登录）")
    p.add_argument("--note-id", dest="note_id", required=True)
    p.set_defaults(func=cmd_like)

    p = _add("follow", help="关注用户（需登录）")
    p.add_argument("--user-id", dest="user_id", required=True)
    p.set_defaults(func=cmd_follow)

    p = _add("comment", help="发表评论 / 回复（需登录）")
    p.add_argument("--note-id", dest="note_id", required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--reply-comment-id", dest="reply_comment_id", default="", help="回复某条评论时传其 id")
    p.set_defaults(func=cmd_comment_create)

    p = _add("comment-delete", help="删除评论（需登录）")
    p.add_argument("--note-id", dest="note_id", required=True)
    p.add_argument("--comment-id", dest="comment_id", required=True)
    p.set_defaults(func=cmd_comment_delete)

    p = _add("comment-like", help="点赞/取消点赞评论（需登录）")
    p.add_argument("--note-id", dest="note_id", required=True)
    p.add_argument("--comment-id", dest="comment_id", required=True)
    p.add_argument("--undo", action="store_true", help="取消点赞")
    p.set_defaults(func=cmd_comment_like)

    p = _add("login-qr", help="扫码登录（输出二维码，可 --wait 轮询）")
    p.add_argument("--fmt", default="text", choices=["text", "png", "svg"],
                   help="二维码输出格式：text 终端字符画 / png 写文件 / svg")
    p.add_argument("--wait", action="store_true", help="轮询直到成功并保存 Cookie")
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--interval", type=float, default=2.0)
    p.set_defaults(func=cmd_login_qr)

    p = _add("login-send-code", help="手机号登录·发送验证码")
    p.add_argument("--phone", required=True)
    p.add_argument("--zone", default="86")
    p.set_defaults(func=cmd_login_send_code)

    p = _add("login-code", help="手机号登录·提交验证码并保存 Cookie")
    p.add_argument("--phone", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--zone", default="86")
    p.set_defaults(func=cmd_login_code)

    p = _add("login-phone-app", help="手机号登录（App 协议：发码→校验→登录）")
    p.add_argument("--phone", required=True)
    p.add_argument("--code", default="", help="验证码；配合 --send-code-only 时可不填")
    p.add_argument("--zone", default="86")
    p.add_argument("--send-code-only", dest="send_code_only", action="store_true")
    p.set_defaults(func=cmd_login_phone_app)

    p = _add("browser-login", help="打开真实浏览器登录并自动保存 Cookie（有桌面时最稳）")
    p.add_argument("--chrome", default="", help="Chrome 可执行文件（默认自动查找）")
    p.add_argument("--port", type=int, default=9333)
    p.add_argument("--profile", default="", help="用户数据目录（可复用已登录 profile）")
    p.add_argument("--headless", action="store_true", help="无头模式（仅复用已登录 profile）")
    p.add_argument("--timeout", type=int, default=600)
    p.set_defaults(func=cmd_browser_login)

    p = _add("doctor", help="网络/接口自检（登录不了/461/300012 先跑它）")
    p.set_defaults(func=cmd_doctor)

    p = _add("expand", help="展开 xhslink 短链，解析 note_id / xsec_token")
    p.add_argument("url")
    p.set_defaults(func=cmd_expand)

    p = _add("note-nowm", help="笔记详情 + 图片去水印原图")
    p.add_argument("--note-id", dest="note_id", default="")
    p.add_argument("--xsec-token", dest="xsec_token", default="")
    p.add_argument("--url")
    p.set_defaults(func=cmd_note_nowm)

    p = _add("metrics", help="阅读上报 enter/exit（需登录；营销向）")
    p.add_argument("--note-id", dest="note_id", required=True)
    p.add_argument("--xsec-token", dest="xsec_token", required=True)
    p.add_argument("--viewer-id", dest="viewer_id", default="")
    p.add_argument("--exit-after", dest="exit_after", type=float, default=0.0, help="进入后停留 N 秒再上报退出")
    p.set_defaults(func=cmd_metrics)

    return parser


def _render_plain(command: str, data: Dict[str, Any]) -> str:
    if command == "search":
        return "\n".join(f"{i+1}. {n['title'] or '(无标题)'}  ❤{n['liked_count']}  by {n['author']}"
                         for i, n in enumerate(data.get("notes", [])))
    if command == "note":
        return "\n".join([f"标题: {data['title']}", f"作者: {data['author']}",
                          f"正文: {data['description'][:160]}",
                          f"图片: {len(data['images'])} 张", f"视频: {'有' if data['video'] else '无'}",
                          f"互动: {data['stats']}"])
    if command == "comments":
        lines = []
        for c in data.get("comments", []):
            lines.append(f"- {c['author']}: {c['content']}  (❤{c['like_count']})")
            for s in c.get("sub_comments", []):
                lines.append(f"    ↳ {s['author']}: {s['content']}")
        return "\n".join(lines)
    if command == "user-notes":
        return "\n".join(f"- {n['title']} ({n['note_id']})" for n in data.get("notes", []))
    return json.dumps(data, ensure_ascii=False, indent=2)


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        data = args.func(args)
    except NeedVerify as exc:
        print(json.dumps({"ok": False, "error": str(exc), "kind": "need_verify"}, ensure_ascii=False),
              file=sys.stderr)
        return 1
    except RiskControl as exc:
        print(json.dumps({"ok": False, "error": str(exc), "kind": "risk_control"}, ensure_ascii=False),
              file=sys.stderr)
        return 1
    except LoginExpired as exc:
        print(json.dumps({"ok": False, "error": str(exc), "kind": "login_expired"}, ensure_ascii=False),
              file=sys.stderr)
        return 1
    except (XhsError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    if args.plain:
        print(_render_plain(args.command, data))
    else:
        print(json.dumps({"ok": True, "command": args.command, "data": data}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
