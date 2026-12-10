"""
session.py — 小红书 Web 接口会话（纯标准库 urllib）。

职责：初始化游客 Cookie、为每个请求注入 x-s / x-s-common / x-rap-param 等安全头、
统一错误分类（461/471 风控、登录过期、无权限…），并把响应解析成纯 Python 结构。

上游契约见 references/xhs-web-api.md。风控（461/471）属平台策略，不是代码 bug——
如实抛出 NeedVerify / RiskControl，由上层提示「降低频率 / 更换 IP / 绑定登录」。
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, Optional

from . import crypto
from .fingerprint import build_fingerprint, update_fingerprint

EDITH_BASE = "https://edith.xiaohongshu.com"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    "content-type": "application/json;charset=UTF-8",
    "origin": "https://www.xiaohongshu.com",
    "referer": "https://www.xiaohongshu.com/",
    "sec-ch-ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
    "user-agent": DEFAULT_UA,
}


class XhsError(RuntimeError):
    """小红书请求的业务/网络错误基类。"""


class NeedVerify(XhsError):
    """461/471：需要扫码 / 滑块等风控验证。"""


class RiskControl(XhsError):
    """其它风控/权限异常（406、无权限、封号等）。"""


class LoginExpired(XhsError):
    """登录态失效。"""


class XhsSession:
    """小红书 Web 会话。

    - 游客模式：本地生成 a1/webId 兜底；部分接口（如搜索）在机房 IP 上仍可能风控。
    - 登录模式：传入 web_session 及配套 Cookie 即可带登录态。
    """

    def __init__(self, cookies: Optional[Dict[str, str]] = None,
                 proxy: str = "", user_agent: str = DEFAULT_UA, timeout: int = 30) -> None:
        self.cookies: Dict[str, str] = dict(cookies or {})
        self.ua = user_agent
        self.timeout = timeout
        self.proxy = proxy
        self.did = str(uuid.uuid4())
        self.sid: str = ""
        self._cookie_string = ""
        self._loadts = int(time.time() * 1000)
        self.fp: Dict[str, Any] = {}
        self._signer: Optional[crypto.Signer] = None

    # ── 初始化 ──
    def init(self) -> "XhsSession":
        """补齐游客 Cookie 并构建指纹 + 签名器。"""
        if "a1" not in self.cookies:
            a1, web_id = crypto.gen_a1_webid()
            self.cookies.setdefault("a1", a1)
            self.cookies.setdefault("webId", web_id)
        self.cookies.setdefault("webBuild", crypto.ARTIFACT_VERSION)
        self.cookies.setdefault("xsecappid", "xhs-pc-web")
        self.cookies.setdefault("loadts", str(self._loadts))
        self.cookies.setdefault("abRequestId", str(uuid.uuid4()))
        self._cookie_string = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        self.fp = build_fingerprint(self.ua, self._cookie_string)
        self._signer = crypto.Signer(self.cookies["a1"], self._loadts, self.fp)
        return self

    # ── 请求 ──
    def _urlopen(self, req: urllib.request.Request):
        if self.proxy and self.proxy.lower() == "system":
            # 用环境变量代理（HTTP(S)_PROXY）
            opener = urllib.request.build_opener(urllib.request.ProxyHandler())
            return opener.open(req, timeout=self.timeout)
        if self.proxy:
            # 仅 http(s) 代理；socks 需外部依赖，这里不支持
            handler = urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy})
            opener = urllib.request.build_opener(handler)
            return opener.open(req, timeout=self.timeout)
        # 直连：显式禁用环境代理，避免误走系统代理
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(req, timeout=self.timeout)

    def request(self, method: str, path: str, params: Optional[Dict[str, Any]] = None,
                data: Optional[Dict[str, Any]] = None, need_sign: bool = True) -> Any:
        """发一次请求；需要签名时自动注入安全头。返回解析后的 JSON。"""
        if self._signer is None:
            self.init()
        url = path if path.startswith("http") else EDITH_BASE + path
        full_url = url
        if params:
            qs = urllib.parse.urlencode(params).replace("%2C", ",")
            full_url = f"{url}?{qs}"

        headers = dict(DEFAULT_HEADERS)
        headers["user-agent"] = self.ua
        headers["Cookie"] = self._cookie_string
        if need_sign:
            headers.update(self._signer.headers(method.upper(), url, params, data, self.cookies))
            self._cookie_string = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
            headers["Cookie"] = self._cookie_string

        body = None
        if data is not None:
            body = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

        req = urllib.request.Request(full_url, data=body, headers=headers, method=method.upper())
        try:
            with self._urlopen(req) as resp:
                raw = resp.read()
                status = resp.status
                resp_headers = resp.headers
        except urllib.error.HTTPError as exc:
            raw = exc.read() or b""
            status = exc.code
            resp_headers = exc.headers
        except urllib.error.URLError as exc:
            raise XhsError(f"网络错误: {exc.reason}")

        return self._handle(status, resp_headers, raw)

    def _handle(self, status: int, headers: Any, raw: bytes) -> Any:
        try:
            payload = json.loads(raw.decode("utf-8", "replace")) if raw else {}
        except ValueError:
            payload = {}
        msg = str(payload.get("msg", "")) if isinstance(payload, dict) else ""
        msg_lower = msg.lower()

        if status in (461, 471):
            vtype = str(headers.get("Verifytype", "") if headers else "")
            if vtype == "124":
                raise NeedVerify("需要扫码验证（461/471, verifyType=124）")
            if vtype == "102":
                raise NeedVerify("需要通过滑块旋转验证码（461/471, verifyType=102）")
            raise RiskControl(f"风控拦截（{status}），请降低频率或更换 IP")
        if status == 406:
            raise RiskControl("406 风控拦截，请降低频率或更换 IP")
        if status != 200:
            raise XhsError(f"HTTP {status}: {raw[:200].decode('utf-8', 'replace')}")

        if isinstance(payload, dict) and payload.get("success") is True:
            return payload
        if msg in ("成功", "ok"):
            return payload

        if "禁言" in msg:
            raise RiskControl(f"账号被禁言: {msg}")
        if "登录已过期" in msg or "登录超时" in msg:
            raise LoginExpired(f"登录态失效: {msg}")
        if "删除" in msg:
            raise XhsError(f"笔记/评论已删除: {msg}")
        if "无权限访问" in msg:
            raise XhsError(f"无权限访问: {msg}")
        if "违规" in msg or "封号" in msg:
            raise RiskControl(f"账号异常: {msg}")
        if "对方设置" in msg or "无法发布评论" in msg:
            raise XhsError(f"无法评论: {msg}")
        if payload:
            return payload
        raise XhsError(f"未识别的响应: {raw[:200].decode('utf-8', 'replace')}")

    # ── 便捷方法（业务 API）──
    def search_notes(self, keyword: str, page: int = 1, page_size: int = 20,
                     sort: str = "general", note_type: int = 0) -> Dict[str, Any]:
        data = {
            "keyword": keyword, "page": page, "page_size": page_size,
            "search_id": _search_id(), "sort": sort, "note_type": note_type,
            "ext_flags": [], "geo": "", "image_formats": ["jpg", "webp", "avif"],
        }
        return self.request("POST", "/api/sns/web/v1/search/notes", data=data)

    def note_detail(self, note_id: str, xsec_token: str) -> Dict[str, Any]:
        data = {
            "source_note_id": note_id, "image_formats": ["jpg", "webp", "avif"],
            "extra": {"need_body_topic": "1"}, "xsec_source": "pc_feed",
            "xsec_token": xsec_token,
        }
        return self.request("POST", "/api/sns/web/v1/feed", data=data)

    def comments(self, note_id: str, xsec_token: str, cursor: str = "") -> Dict[str, Any]:
        params = {"note_id": note_id, "cursor": cursor, "top_comment_id": "",
                  "image_formats": "jpg,webp,avif", "xsec_token": xsec_token}
        return self.request("GET", "/api/sns/web/v2/comment/page", params=params)

    def user_notes(self, user_id: str, num: int = 30, cursor: str = "") -> Dict[str, Any]:
        params = {"num": num, "cursor": cursor, "user_id": user_id,
                  "image_formats": "jpg,webp,avif", "xsec_source": "pc_feed"}
        return self.request("GET", "/api/sns/web/v1/user_posted", params=params)

    def self_info(self) -> Dict[str, Any]:
        return self.request("GET", "/api/sns/web/v2/user/me")

    def sub_comments(self, note_id: str, root_comment_id: str, num: int = 30,
                     cursor: str = "") -> Dict[str, Any]:
        params = {"note_id": note_id, "root_comment_id": root_comment_id,
                  "num": num, "cursor": cursor}
        return self.request("GET", "/api/sns/web/v2/comment/sub/page", params=params)

    def homefeed(self, category: str = "homefeed_recommend", cursor_score: str = "",
                 note_index: int = 0) -> Dict[str, Any]:
        """首页推荐流。category 见 parse.HOME_CATEGORIES。"""
        data = {
            "cursor_score": cursor_score, "num": 25, "refresh_type": 1, "note_index": note_index,
            "unread_begin_note_id": "", "unread_end_note_id": "", "unread_note_count": 0,
            "category": category, "search_key": "", "need_num": 10,
            "image_formats": ["jpg", "webp", "avif"], "need_filter_image": False,
        }
        return self.request("POST", "/api/sns/web/v1/homefeed", data=data)

    # ── 写操作（需登录 Cookie）──
    def like_note(self, note_id: str) -> Dict[str, Any]:
        return self.request("POST", "/api/sns/web/v1/note/like", data={"note_oid": note_id})

    def follow_user(self, target_user_id: str) -> Dict[str, Any]:
        return self.request("POST", "/api/sns/web/v1/user/follow", data={"target_user_id": target_user_id})

    def create_comment(self, note_id: str, content: str) -> Dict[str, Any]:
        return self.request("POST", "/api/sns/web/v1/comment/post",
                            data={"note_id": note_id, "content": content, "at_users": []})

    def reply_comment(self, note_id: str, comment_id: str, content: str) -> Dict[str, Any]:
        return self.request("POST", "/api/sns/web/v1/comment/post",
                            data={"note_id": note_id, "content": content,
                                  "target_comment_id": comment_id, "at_users": []})

    def delete_comment(self, note_id: str, comment_id: str) -> Dict[str, Any]:
        return self.request("POST", "/api/sns/web/v1/comment/delete",
                            data={"note_id": note_id, "comment_id": comment_id})

    def like_comment(self, note_id: str, comment_id: str, undo: bool = False) -> Dict[str, Any]:
        path = "/api/sns/web/v1/comment/dislike" if undo else "/api/sns/web/v1/comment/like"
        return self.request("POST", path, data={"note_id": note_id, "comment_id": comment_id})

    def metrics_report(self, note_id: str, note_type: int, request_id: str, viewer_id: str,
                       author_id: str, enter: bool = True) -> Dict[str, Any]:
        """阅读上报：enter=True 进入(report_type=3)，否则退出(report_type=2)。"""
        data = {
            "note_id": note_id, "note_type": note_type, "report_type": 3 if enter else 2,
            "stress_test": False, "trace": {"request_id": request_id},
            "viewer": {"user_id": viewer_id, "followed_author": 0},
            "author": {"user_id": author_id},
            "interaction": {"like": 0, "collect": 0, "comment": 0,
                            "comment_read": 0 if enter else 1},
            "note": {"stay_seconds": 0},
            "other": {"platform": "web"},
        }
        return self.request("POST", "/api/sns/web/v1/note/metrics_report", data=data)

    # 阅读上报用的基础信息：note_type 与作者 id
    def note_meta(self, note_id: str, xsec_token: str) -> Dict[str, Any]:
        payload = self.note_detail(note_id, xsec_token)
        data = payload.get("data") or payload.get("result") or {}
        items = data.get("items") if isinstance(data, dict) else None
        first = items[0] if isinstance(items, list) and items else {}
        card = first.get("note_card") if isinstance(first.get("note_card"), dict) else first
        user = card.get("user") if isinstance(card.get("user"), dict) else {}
        return {"note_type": 1 if card.get("type") == "normal" else 2,
                "author_id": user.get("user_id") or user.get("userid") or ""}


# ── 手机号登录（Web 端未知完整链路，回落到 App 端签名接口，需 x-xhs-s / 设备字段，风控强）──

APP_API_BASE = "https://edith.xiaohongshu.com"


def app_send_code(session: XhsSession, phone: str, zone: str = "86") -> Dict[str, Any]:
    """App 端短信验证码：GET /api/sns/v1/system_service/vfc_code。

    ⚠️ 该接口属 App 协议，机房 IP 常被判风控（406）；可配合住宅代理再试。
    """
    return session.request("GET", "/api/sns/v1/system_service/vfc_code",
                           params={"phone": phone, "zone": zone, "type": "login"})


def app_check_code(session: XhsSession, phone: str, code: str, zone: str = "86") -> Dict[str, Any]:
    """App 端校验验证码：GET /api/sns/v1/system_service/check_code → data.token(mobile_token)。"""
    return session.request("GET", "/api/sns/v1/system_service/check_code",
                           params={"phone": phone, "zone": zone, "code": code, "type": "login"})


def _search_id() -> str:
    """小红书 search_id：时间戳<<64 加随机数后转 36 进制。"""
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    number = (int(time.time() * 1000) << 64) + int(time.time_ns() % 2147483646)
    if number == 0:
        return "0"
    out = ""
    while number:
        number, rem = divmod(number, 36)
        out = alphabet[rem] + out
    return out
