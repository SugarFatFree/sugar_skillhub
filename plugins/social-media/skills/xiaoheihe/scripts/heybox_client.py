#!/usr/bin/env python3
"""
heybox_client.py — 小黑盒（XiaoheiHe）Web/App 接口命令行客户端。

设计目标：只用 Python 3.8+ 标准库（urllib / hashlib / json），零外部依赖，开箱即跑。
所有子命令输出 JSON（--json，默认）或简洁人读文本；错误统一走退出码约定：
  0 = 成功；1 = 业务/网络失败；2 = 用法错误（参数缺失等）。

支持的接口（以平台当前 Web / App 契约整理，可能随上游改版变化）：
  · 帖子详情      GET  /bbs/app/link/tree           （hkey 签名 + 可选 Cookie）
  · 游戏搜索      GET  /bbs/app/api/general/search/v1?search_type=game （hkey 签名）
  · 全球区价      GET  /game/get_game_global_prices/ （免签名，需 Referer）
  · 历史价格      GET  /game/get_game_prices/history/v2 （hkey 签名）
  · 扫码登录      GET  /account/get_qrcode_url/ + /account/qr_state/ （匿名）
  · 当前登录态    GET  /bbs/app/api/user/permission    （hkey 签名 + Cookie）

签名（hkey）：path 规整成 /a/b/ 后，与时间戳、nonce 逐字符映射到固定字母表、交错、
MD5、尾部混淆，最后拼 2 位校验和。实现见 `hkey()`，为纯函数、可单测。

安全约定：Cookie / 二维码票据属敏感信息，只在显式 --show-cookie 时才落盘或打印；
默认日志只记「登录成功/失败/过期」这类结论，不打印凭据。
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

API_BASE = "https://api.xiaoheihe.cn"
WEB_BASE = "https://www.xiaoheihe.cn"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)
TIMEOUT_S = 20

# 小黑盒 Web 客户端固定参数（随上游版本走，见 references/api-contract.md）
WEB_CLIENT_PARAMS: Dict[str, str] = {
    "os_type": "web",
    "app": "web",
    "client_type": "web",
    "version": "999.0.4",
    "web_version": "2.5",
    "x_client_type": "web",
    "x_app": "heybox_website",
    "x_os_type": "Windows",
    "device_info": "Chrome",
    "_notip": "true",
}

# hkey 字母表（web 通道版本）
_HKEY_ALPHABET = "AB45STUVWZEFGJ6CH01D237IXYPQRKLMN89"

# 接口路径（hkey 以「完整调用路径」计算）
PATH_LINK_TREE = "/bbs/app/link/tree"
PATH_SEARCH = "/bbs/app/api/general/search/v1"
PATH_GLOBAL_PRICES = "/game/get_game_global_prices/"
PATH_PRICE_HISTORY = "/game/get_game_prices/history/v2"
PATH_QRCODE = "/account/get_qrcode_url/"
PATH_QR_STATE = "/account/qr_state/"
PATH_PERMISSION = "/bbs/app/api/user/permission"
PATH_FEED = "/bbs/app/feeds"
PATH_TOPIC_INDEX = "/bbs/app/api/topic/index/"
PATH_TOPIC_FEED = "/bbs/app/topic/feeds"
PATH_GAME_DETAIL = "/game/get_game_detail/"
PATH_CONSOLE_DETAIL = "/game/console/get_game_detail/"
PATH_USERINFO = "/bbs/app/profile/user/info"
PATH_COMMENT_CREATE = "/bbs/app/comment/create"
PATH_PUBLISH = "/bbs/app/api/link/post"


# ────────────────────────────────────────────────────────────────────────────
# hkey 签名（纯函数，可单测）
# ────────────────────────────────────────────────────────────────────────────


def normalize_path(path: str) -> str:
    """把任意路径规整成 ``/a/b/``（首尾各一个斜杠，去掉空段）。"""
    return "/" + "/".join(part for part in str(path).split("/") if part) + "/"


def _map(value: str, alphabet: str) -> str:
    """逐字符按 ord % len(alphabet) 映射到给定字母表。"""
    return "".join(alphabet[ord(c) % len(alphabet)] for c in value)


def _mul2(v: int) -> int:
    """GF(2^8) 上乘 2（多项式 0x1B），等价 JS 的 (v<<1)^27 截断。"""
    return ((v << 1) ^ 0x1B) & 0xFF if v & 0x80 else (v << 1) & 0xFF


def _mix_tail(values: List[int]) -> List[int]:
    """对尾部 4 字节做一轮 GF(2^8) 线性混合（固定常量组合）。"""
    m2 = _mul2
    m3 = lambda v: m2(v) ^ v
    m4 = lambda v: m3(m2(v))
    m8 = lambda v: m4(m3(m2(v)))
    m14 = lambda v: m8(v) ^ m4(v) ^ m3(v)
    a, b, c, d = values[:4]
    return [
        m14(a) ^ m8(b) ^ m4(c) ^ m3(d),
        m3(a) ^ m14(b) ^ m8(c) ^ m4(d),
        m4(a) ^ m3(b) ^ m14(c) ^ m8(d),
        m8(a) ^ m4(b) ^ m3(c) ^ m14(d),
        *values[4:],
    ]


def hkey(path: str, timestamp: int, nonce: str) -> str:
    """计算 web 通道 hkey：5 位前缀 + 2 位校验和。纯函数，同输入同输出。"""
    normalized = normalize_path(path)
    # 时间戳部分只取字母表去掉最后 2 位
    time_part = _map(str(timestamp), _HKEY_ALPHABET[:-2])
    path_part = _map(normalized, _HKEY_ALPHABET)
    nonce_part = _map(str(nonce), _HKEY_ALPHABET)

    parts = (time_part, path_part, nonce_part)
    interleaved = "".join(
        part[i] for i in range(max(len(p) for p in parts)) for part in parts if i < len(part)
    )[:20]
    digest = hashlib.md5(interleaved.encode()).hexdigest()

    mixed = _mix_tail([ord(c) for c in digest[-6:]])
    checksum = str(sum(mixed) % 100).zfill(2)
    return f"{_map(digest[:5], _HKEY_ALPHABET[:-4])}{checksum}"


def sign_params(path: str, base: Optional[Dict[str, Any]] = None,
                device_id: str = "", now: Optional[int] = None) -> Dict[str, str]:
    """给查询参数补上 _time / nonce / hkey（可选 device_id）。now 仅供测试固定时间戳。"""
    params: Dict[str, str] = {k: str(v) for k, v in (base or {}).items()}
    ts = int(time.time()) if now is None else int(now)
    nonce = hashlib.md5(f"{ts}{secrets.token_hex(16)}".encode()).hexdigest().upper()
    params.update(_time=str(ts), nonce=nonce, hkey=hkey(path, ts, nonce))
    if device_id:
        params["device_id"] = device_id
    return params


# 写请求（发表评论等）的 web 客户端参数：与读请求不同，web_version=3.0 且去掉 device_info/_notip
WRITE_CLIENT_PARAMS = {"app": "heybox", "web_version": "3.0", "version": "999.0.4", "x_client_version": ""}

# v16 写签名固定常量（来自浏览器公开包，非账号凭据；上游可能轮换）
_WRITE_RND16_KEY_B64 = "HFFSTsqmvG3uGxPNXDQW+1VARfqgG4nT6LS1PX7F8NQ="
_WRITE_RND16_AAD = b"heybox-rnd:v16"


def build_write_rnd(nonce: str, timestamp: str, pathname: str = "", iv: Optional[bytes] = None) -> str:
    """生成写请求 `_rnd`：`16:<base64url(iv||ct||tag)>`（AES-256-GCM，纯标准库实现）。"""
    from _aesgcm import encrypt
    key = base64.b64decode(_WRITE_RND16_KEY_B64)
    iv = iv or secrets.token_bytes(12)
    path = pathname if pathname.endswith("/") else f"{pathname}/"
    plaintext = json.dumps([str(timestamp), str(nonce), path], ensure_ascii=False,
                           separators=(",", ":")).encode("utf-8")
    ciphertext, tag = encrypt(key, iv, plaintext, _WRITE_RND16_AAD)
    return "16:" + base64.urlsafe_b64encode(iv + ciphertext + tag).decode("ascii").rstrip("=")


def write_params(path: str, base: Optional[Dict[str, Any]] = None,
                 device_id: str = "", now: Optional[int] = None) -> Dict[str, str]:
    """构造写请求查询参数：写客户端参数 + 签名 + `_rnd`。"""
    params = sign_params(path, {**WRITE_CLIENT_PARAMS, **(base or {})}, device_id=device_id, now=now)
    params["_rnd"] = build_write_rnd(params["nonce"], params["_time"], path)
    return params


# ────────────────────────────────────────────────────────────────────────────
# HTTP / 凭据
# ────────────────────────────────────────────────────────────────────────────


def _cookie_header(cookies: Dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in cookies.items())


_PROXY = ""  # 由 --proxy 设置；"" = 直连；"system" = 用环境变量代理（HTTP(S)_PROXY）


def _open(req: urllib.request.Request, timeout: int):
    """按 _PROXY 选择直连 / 显式代理 / 系统环境代理。

    默认直连（显式禁用环境代理，避免误走系统代理——有些环境代理对目标站点不可用会导致「连接被重置」）。
    运行环境必须走代理时，用 `--proxy system` 沿用 HTTP(S)_PROXY，或 `--proxy http://host:port` 显式指定。
    """
    if _PROXY and _PROXY.lower() == "system":
        # 空 ProxyHandler 参数 = 交由 urllib 读取环境变量代理
        return urllib.request.build_opener(urllib.request.ProxyHandler()).open(req, timeout=timeout)
    if _PROXY:
        handler = urllib.request.ProxyHandler({"http": _PROXY, "https": _PROXY})
        return urllib.request.build_opener(handler).open(req, timeout=timeout)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(req, timeout=timeout)


def _do(method: str, path_or_url: str, params: Dict[str, Any],
        cookies: Optional[Dict[str, str]] = None, referer: str = WEB_BASE + "/",
        timeout: int = TIMEOUT_S, body: Optional[bytes] = None,
        content_type: Optional[str] = None, capture: Optional[Dict[str, Any]] = None) -> Any:
    """capture（可选）：传入 dict 时，把响应头与 Set-Cookie 原始列表写入其中，便于需要会话 Cookie 的登录流程。"""
    url = path_or_url if path_or_url.startswith("http") else API_BASE + path_or_url
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    headers = {
        "User-Agent": DEFAULT_UA,
        "Accept": "application/json, text/plain, */*",
        "Referer": referer,
        "Origin": WEB_BASE,
        "X-Requested-With": "XMLHttpRequest",
    }
    if content_type:
        headers["Content-Type"] = content_type
    if cookies:
        headers["Cookie"] = _cookie_header(cookies)
    req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
    try:
        with _open(req, timeout) as resp:
            raw = resp.read()
            if capture is not None:
                capture["status"] = resp.status
                capture["headers"] = dict(resp.headers.items())
                capture["set_cookie"] = resp.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as exc:  # 4xx/5xx
        raw = exc.read() or b""
        if capture is not None:
            capture["status"] = exc.code
            capture["set_cookie"] = exc.headers.get_all("Set-Cookie") or [] if exc.headers else []
        raise RuntimeError(f"HTTP {exc.code}: {raw[:200].decode('utf-8', 'replace')}")
    except urllib.error.URLError as exc:  # 网络 / DNS / 超时
        raise RuntimeError(f"网络错误: {exc.reason}")
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        raise RuntimeError(f"返回了无法解析的内容: {raw[:200].decode('utf-8', 'replace')}")


def http_get(path_or_url: str, params: Dict[str, Any], cookies: Optional[Dict[str, str]] = None,
             referer: str = WEB_BASE + "/", timeout: int = TIMEOUT_S,
             capture: Optional[Dict[str, Any]] = None) -> Any:
    """发 GET 请求并按 JSON 解析；HTTP 层错误抛 RuntimeError（由上层转退出码 1）。"""
    return _do("GET", path_or_url, params, cookies=cookies, referer=referer, timeout=timeout,
               capture=capture)


def http_post(path_or_url: str, params: Dict[str, Any], data: Dict[str, Any],
              cookies: Optional[Dict[str, str]] = None, referer: str = WEB_BASE + "/",
              timeout: int = TIMEOUT_S) -> Any:
    """发表单 POST 请求（小黑盒写接口用 application/x-www-form-urlencoded）。"""
    body = urllib.parse.urlencode(data).encode("utf-8")
    return _do("POST", path_or_url, params, cookies=cookies, referer=referer, timeout=timeout,
               body=body, content_type="application/x-www-form-urlencoded;charset=utf-8")


def load_cookies(args: argparse.Namespace) -> Dict[str, str]:
    """按优先级读取 Cookie：--cookie > --cookie-file > assets/config.json。"""
    if getattr(args, "cookie", None):
        return _parse_cookie_string(args.cookie)
    path = getattr(args, "cookie_file", None) or _default_config_cookie_path()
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


def _default_config_cookie_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "assets", "config.json")


def _status_guard(payload: Any) -> Dict[str, Any]:
    """统一 status 判定：status == ok 才继续；否则抛 RuntimeError 携带 msg。"""
    if not isinstance(payload, dict):
        raise RuntimeError("返回结构异常（非 JSON 对象）")
    status = str(payload.get("status") or "")
    if status not in ("", "ok"):
        msg = str(payload.get("msg") or status)
        hint = "（可能需要登录或触发了人机验证：show_captcha）" if status == "show_captcha" else ""
        raise RuntimeError(f"接口返回异常: {msg}{hint}")
    return payload


# ────────────────────────────────────────────────────────────────────────────
# 帖子解析
# ────────────────────────────────────────────────────────────────────────────


def extract_link_id(text: str) -> Optional[str]:
    """从分享链接 / App 接口链接中抽取 link_id。"""
    import re
    if not text:
        return None
    patterns = (
        r"xiaoheihe\.cn/(?:app/)?bbs/link/([0-9]+)",
        r"api\.xiaoheihe\.cn/(?:v3/)?bbs/app/link/tree\?[^\s]*?link_id=([0-9]+)",
        r"link_id=([0-9]+)",
    )
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def _block_images(raw: Any) -> List[str]:
    """从 item_list / content 的块结构里挖图片地址（块可能是 JSON 字符串或嵌套 list）。"""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else []
        except ValueError:
            return []
    if not isinstance(raw, list):
        return []
    urls: List[str] = []
    queue = list(raw)
    while queue:
        block = queue.pop(0)
        if isinstance(block, list):
            queue.extend(block)
        elif isinstance(block, dict):
            typ = str(block.get("type") or "").lower()
            if typ in ("img", "image", "photo"):
                url = block.get("url") or block.get("src") or block.get("image")
                if isinstance(url, str) and url.startswith("http"):
                    urls.append(url)
            for key in ("children", "blocks", "items", "list"):
                if isinstance(block.get(key), list):
                    queue.extend(block[key])
    return list(dict.fromkeys(urls))


def parse_post(payload: Dict[str, Any], link_id: str) -> Dict[str, Any]:
    """把 /bbs/app/link/tree 响应解析成统一结构。"""
    result = payload.get("result") or {}
    link = None
    for key in ("link", "post", "link_info", "topic"):
        if isinstance(result.get(key), dict):
            link = result[key]
            break
    if not link:
        raise RuntimeError("没拿到帖子内容（可能已删除，或需要登录）")

    def pick(*keys: str) -> str:
        for k in keys:
            v = link.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        return ""

    body = pick("text", "description", "desc")
    images = _block_images(link.get("item_list")) or _block_images(link.get("content"))
    video = pick("video_url")
    user = link.get("user") or {}
    topics = [str(t.get("name")) for t in (link.get("topics") or [])
              if isinstance(t, dict) and t.get("name")]
    return {
        "link_id": link_id,
        "title": pick("title", "share_title", "link_title") or (body[:40] if body else "小黑盒帖子"),
        "author": str(user.get("username") or user.get("nickname") or user.get("name") or ""),
        "description": body,
        "url": f"https://www.xiaoheihe.cn/app/bbs/link/{link_id}",
        "create_at": _to_int(link.get("create_at") or link.get("time")),
        "stats": {
            "like": _to_int(link.get("up")),
            "comment": _to_int(link.get("comment_num")),
            "favorite": _to_int(link.get("favour_count")),
        },
        "topics": topics,
        "images": images,
        "video": video,
    }


def _first(d: Dict[str, Any], *keys: str) -> Any:
    for k in keys:
        v = d.get(k)
        if v not in (None, "", []):
            return v
    return None


def parse_feed(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """解析推荐流 / 分区帖子流：result/data 里的 links/items/list。"""
    data = payload.get("result") or payload.get("data") or payload
    if isinstance(data, dict):
        rows = _first(data, "links", "items", "list") or []
    elif isinstance(data, list):
        rows = data
    else:
        rows = []
    out: List[Dict[str, Any]] = []
    for raw in rows if isinstance(rows, list) else []:
        if not isinstance(raw, dict):
            continue
        user = raw.get("user") or raw.get("author") or {}
        user = user if isinstance(user, dict) else {}
        # 推荐流用 userid（无内嵌 user 对象）；thumbs/imgs 为封面候选
        thumbs = raw.get("thumbs") or raw.get("imgs") or []
        cover = str(_first(raw, "image", "cover", "thumb") or (thumbs[0] if thumbs else ""))
        out.append({
            "link_id": str(_first(raw, "linkid", "link_id", "post_id", "id") or ""),
            "title": str(_first(raw, "title", "share_title", "link_title") or ""),
            "content": str(_first(raw, "description", "content", "text", "summary") or ""),
            "author": str(_first(user, "username", "nickname", "name") or ""),
            "author_id": str(_first(user, "userid", "uid", "heybox_id", "user_id")
                             or _first(raw, "userid", "author_id") or ""),
            "like": _to_int(_first(raw, "up", "like_num", "like")),
            "comment": _to_int(_first(raw, "comment_num", "comment")),
            "create_at": _to_int(_first(raw, "create_at", "created_at", "time")),
            "cover": cover,
            "topics": [str(t.get("name")) for t in (raw.get("topics") or []) if isinstance(t, dict) and t.get("name")],
        })
    return out


def parse_topic_catalog(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """解析分区目录：递归扁平化 topics_list。"""
    data = payload.get("result") or payload.get("data") or payload
    raw = data.get("topics_list") if isinstance(data, dict) else None
    topics: List[Dict[str, Any]] = []

    def walk(nodes: Any) -> None:
        for node in nodes if isinstance(nodes, list) else []:
            if not isinstance(node, dict):
                continue
            tid = str(_first(node, "topic_id", "id") or "")
            name = str(_first(node, "name", "topic_name") or "")
            if tid and name:
                topics.append({"topic_id": tid, "name": name})
            for key in ("topics", "children", "list", "sub_topics"):
                if isinstance(node.get(key), list):
                    walk(node[key])

    walk(raw)
    return topics


def parse_game_detail(payload: Dict[str, Any], ident: Any) -> Dict[str, Any]:
    """解析游戏详情：名称、平台、价格、评分、简介、发售信息。"""
    data = payload.get("result") or payload.get("data") or {}
    game = data.get("game") if isinstance(data.get("game"), dict) else data
    if not isinstance(game, dict):
        raise RuntimeError("没拿到游戏详情")
    price = game.get("price") if isinstance(game.get("price"), dict) else {}
    # 平台：优先结构化平台字段，兼容 platforms_list / platf（小黑盒游戏详情用平台名而非 key）
    platforms = []
    for p in (game.get("platforms_list") or game.get("platform_infos") or []):
        if isinstance(p, dict):
            key = p.get("key") or p.get("name")
            if key:
                platforms.append(key)
    if not platforms and isinstance(game.get("platf"), str):
        platforms = [game["platf"]]
    tags = [str(t.get("name")) for t in (game.get("common_tags") or game.get("tags") or [])
            if isinstance(t, dict) and t.get("name")]
    return {
        "steam_appid": game.get("steam_appid") or (ident if isinstance(ident, int) else None),
        "name": str(_first(game, "name", "game_name", "title") or ""),
        "name_en": str(game.get("name_en") or ""),
        "type": game.get("game_type") or game.get("type"),
        "platforms": platforms,
        "price": {"current": price.get("current"), "initial": price.get("initial"),
                  "discount": price.get("discount")} if price else None,
        "heybox_price": game.get("heybox_price"),
        "score": _first(game, "score", "impression_score", "rating"),
        "score_desc": game.get("score_desc"),
        "online": game.get("user_num"),
        "follow_num": game.get("follow_num"),
        "is_free": bool(game.get("is_free")),
        "release_date": _first(game, "release_date", "publish_date", "release_time"),
        "developer": _first(game, "developer", "developers"),
        "publisher": _first(game, "publisher", "publishers"),
        "description": str(_first(game, "about_the_game", "description", "brief", "intro") or ""),
        "cover": str(_first(game, "image", "cover", "appicon") or ""),
        "tags": tags,
    }


def parse_comments(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """解析帖子评论（楼层树）。上游结构多变，按候选键降级。"""
    data = payload.get("result") or payload.get("data") or {}
    rows = _first(data, "comments", "links", "list") if isinstance(data, dict) else data
    out: List[Dict[str, Any]] = []
    for raw in rows if isinstance(rows, list) else []:
        if not isinstance(raw, dict):
            continue
        user = raw.get("user") or {}
        user = user if isinstance(user, dict) else {}
        out.append({
            "comment_id": str(_first(raw, "comment_id", "id") or ""),
            "content": str(_first(raw, "text", "content", "comment") or ""),
            "author": str(_first(user, "username", "nickname", "name") or ""),
            "like": _to_int(_first(raw, "up", "like_num", "like")),
            "create_at": _to_int(_first(raw, "create_at", "time")),
            "floor": _to_int(_first(raw, "floor", "floor_num")),
        })
    return out


def parse_user_profile(payload: Dict[str, Any]) -> Dict[str, Any]:
    """解析用户主页信息。"""
    data = payload.get("result") or payload.get("data") or {}
    user = data.get("user") if isinstance(data.get("user"), dict) else data
    if not isinstance(user, dict):
        user = {}
    return {
        "user_id": str(_first(user, "userid", "heybox_id", "user_id", "id") or ""),
        "nickname": str(_first(user, "username", "nickname", "name") or ""),
        "avatar": str(_first(user, "avatar", "avatar_url") or ""),
        "level": _first(user, "level", "exp"),
        "follows": _to_int(_first(user, "follow_count", "follows")),
        "fans": _to_int(_first(user, "fans_count", "fans")),
        "signature": str(_first(user, "signature", "desc", "bio") or ""),
    }


def _to_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


# ────────────────────────────────────────────────────────────────────────────
# 游戏搜索 / 价格
# ────────────────────────────────────────────────────────────────────────────


def parse_search(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """解析「游戏」搜索结果：只取 type=game 的条目。"""
    rows = ((payload.get("result") or {}).get("items")) if isinstance(payload.get("result"), dict) else None
    if not isinstance(rows, list):
        raise RuntimeError("搜索结果缺少 items")
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("type") != "game":
            continue
        info = row.get("info")
        if not isinstance(info, dict):
            continue
        gid = info.get("steam_appid")
        if not isinstance(gid, int) or gid <= 0:
            continue
        platforms = [p.get("key") for p in (info.get("platform_infos") or []) if isinstance(p, dict)]
        price = info.get("price") if isinstance(info.get("price"), dict) else {}
        out.append({
            "name": str(info.get("name") or "").strip(),
            "steam_appid": gid,
            "type": info.get("game_type"),
            "platforms": platforms,
            "price": price.get("current") if price else None,
            "price_initial": price.get("initial") if price else None,
            "discount": price.get("discount") if price else None,
            "score": info.get("score"),
            "image": info.get("image"),
        })
    return out


def parse_region_prices(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """解析全球区价：result.prices[]（金额已折算人民币）。"""
    prices = ((payload.get("result") or {}).get("prices")) if isinstance(payload.get("result"), dict) else None
    regions: List[Dict[str, Any]] = []
    seen = set()
    for item in prices if isinstance(prices, list) else []:
        if not isinstance(item, dict):
            continue
        code = str(item.get("cc") or "").upper()
        if not code or code in seen:
            continue
        seen.add(code)
        regions.append({
            "cc": code,
            "name": str(item.get("name") or "").strip(),
            "current": item.get("current"),
            "initial": item.get("initial"),
            "discount": item.get("discount"),
        })
    return regions


def parse_price_history(payload: Dict[str, Any]) -> Dict[str, Any]:
    """解析历史价格；上游未登录时常返回空 result，视为「暂无数据」而非失败。"""
    result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    return {
        "raw": result,
        "empty": not bool(result),
    }


# ────────────────────────────────────────────────────────────────────────────
# 子命令实现
# ────────────────────────────────────────────────────────────────────────────


def cmd_post(args: argparse.Namespace) -> Dict[str, Any]:
    link_id = args.link_id or extract_link_id(args.url or "")
    if not link_id:
        raise RuntimeError("没认出帖子编号：请传 --link-id 或含 link_id 的链接")
    params = sign_params(PATH_LINK_TREE, {
        **WEB_CLIENT_PARAMS,
        "heybox_id": "-1",
        "link_id": link_id,
        "owner_only": "1",
    })
    payload = http_get(PATH_LINK_TREE, params, cookies=load_cookies(args),
                       referer=f"{WEB_BASE}/app/bbs/link/{link_id}")
    payload = _status_guard(payload)
    return parse_post(payload, link_id)


def cmd_search(args: argparse.Namespace) -> Dict[str, Any]:
    if not args.keyword.strip():
        raise RuntimeError("请提供搜索关键词")
    params = sign_params(PATH_SEARCH, {**WEB_CLIENT_PARAMS, "q": args.keyword.strip(),
                                        "search_type": "game", "page": "1"})
    payload = http_get(PATH_SEARCH, params, cookies=load_cookies(args),
                       referer=f"{WEB_BASE}/app/search/list")
    payload = _status_guard(payload)
    items = parse_search(payload)
    return {"keyword": args.keyword.strip(), "count": len(items), "items": items}


def cmd_price_regions(args: argparse.Namespace) -> Dict[str, Any]:
    params = {"lang": "zh-cn", "os_type": "web", "offset": 0, "limit": 100,
              "steam_appid": str(args.appid)}
    payload = http_get(PATH_GLOBAL_PRICES, params,
                       referer=f"{WEB_BASE}/app/topic/game/pc/{args.appid}")
    payload = _status_guard(payload)
    regions = parse_region_prices(payload)
    return {"steam_appid": args.appid, "count": len(regions), "regions": regions}


def cmd_feed(args: argparse.Namespace) -> Dict[str, Any]:
    """推荐流（首页信息流），可选按 topic 分区。"""
    if getattr(args, "topic", ""):
        tid = args.topic
        params = sign_params(PATH_TOPIC_FEED, {
            **WEB_CLIENT_PARAMS, "topic_id": tid, "offset": args.offset,
            "limit": args.limit, "lastval": args.lastval, "dw": "720",
        }, device_id=args.device_id)
        payload = http_get(PATH_TOPIC_FEED, params, cookies=load_cookies(args),
                           referer=f"{WEB_BASE}/app/topic/game/pc/{tid}")
    else:
        params = sign_params(PATH_FEED, {**WEB_CLIENT_PARAMS, "app": "heybox",
                                         "pull": 0, "offset": args.offset}, device_id=args.device_id)
        payload = http_get(PATH_FEED, params, cookies=load_cookies(args), referer=WEB_BASE + "/")
    payload = _status_guard(payload)
    posts = parse_feed(payload)
    return {"count": len(posts), "offset": args.offset, "posts": posts}


def cmd_topics(args: argparse.Namespace) -> Dict[str, Any]:
    """分区目录（真实分区列表）。"""
    params = sign_params(PATH_TOPIC_INDEX, {**WEB_CLIENT_PARAMS, "type": "list"}, device_id=args.device_id)
    payload = http_get(PATH_TOPIC_INDEX, params, cookies=load_cookies(args), referer=WEB_BASE + "/")
    payload = _status_guard(payload)
    topics = parse_topic_catalog(payload)
    return {"count": len(topics), "topics": topics}


def cmd_game(args: argparse.Namespace) -> Dict[str, Any]:
    """游戏详情（Steam 用 --steam-appid；主机条目用 --game-id）。"""
    if args.steam_appid:
        path, base = PATH_GAME_DETAIL, {**WEB_CLIENT_PARAMS, "steam_appid": str(args.steam_appid)}
        ident: Any = args.steam_appid
        referer = f"{WEB_BASE}/app/topic/game/pc/{args.steam_appid}"
    elif args.game_id:
        path, base = PATH_CONSOLE_DETAIL, {**WEB_CLIENT_PARAMS, "appid": str(args.game_id)}
        ident = args.game_id
        referer = f"{WEB_BASE}/app/topic/game/console/{args.game_id}"
    else:
        raise RuntimeError("请提供 --steam-appid（PC）或 --game-id（主机条目）")
    params = sign_params(path, base, device_id=args.device_id)
    payload = http_get(path, params, cookies=load_cookies(args), referer=referer)
    payload = _status_guard(payload)
    return parse_game_detail(payload, ident)


def cmd_user(args: argparse.Namespace) -> Dict[str, Any]:
    """用户主页信息。"""
    params = sign_params(PATH_USERINFO, {**WEB_CLIENT_PARAMS, "user_id": str(args.user_id)},
                         device_id=args.device_id)
    payload = http_get(PATH_USERINFO, params, cookies=load_cookies(args),
                       referer=f"{WEB_BASE}/app/bbs/user/{args.user_id}")
    payload = _status_guard(payload)
    return parse_user_profile(payload)


def cmd_comments(args: argparse.Namespace) -> Dict[str, Any]:
    """帖子评论列表（复用帖子树接口，取楼层评论）。"""
    link_id = args.link_id or extract_link_id(args.url or "")
    if not link_id:
        raise RuntimeError("请提供 --link-id 或帖子链接 --url")
    params = sign_params(PATH_LINK_TREE, {
        **WEB_CLIENT_PARAMS, "heybox_id": "-1", "link_id": link_id,
    }, device_id=args.device_id)
    payload = http_get(PATH_LINK_TREE, params, cookies=load_cookies(args),
                       referer=f"{WEB_BASE}/app/bbs/link/{link_id}")
    payload = _status_guard(payload)
    return {"link_id": link_id, "comments": parse_comments(payload)}


def cmd_comment_create(args: argparse.Namespace) -> Dict[str, Any]:
    """发表评论 / 回复（写请求，需登录 Cookie）。"""
    cookies = load_cookies(args)
    if not cookies:
        raise RuntimeError("发表评论需要登录 Cookie（--cookie 或 assets/config.json）")
    link_id = args.link_id or extract_link_id(args.url or "")
    if not link_id:
        raise RuntimeError("请提供 --link-id 或帖子链接 --url")
    data = {"link_id": str(link_id), "text": args.text}
    if args.reply_id:
        data["reply_id"] = str(args.reply_id)
    params = write_params(PATH_COMMENT_CREATE, {"heybox_id": cookies.get("heybox_id", "-1")},
                          device_id=args.device_id)
    payload = http_post(PATH_COMMENT_CREATE, params, data, cookies=cookies,
                        referer=f"{WEB_BASE}/app/bbs/link/{link_id}")
    if not isinstance(payload, dict) or payload.get("status") not in ("", "ok", None):
        raise RuntimeError(f"发表评论失败: {payload.get('msg') if isinstance(payload, dict) else payload}")
    return {"link_id": link_id, "ok": True}


def cmd_sign(args: argparse.Namespace) -> Dict[str, Any]:
    import tasks
    return tasks.sign(load_cookies(args))


def cmd_task_list(args: argparse.Namespace) -> Dict[str, Any]:
    import tasks
    return tasks.task_list(load_cookies(args))


def cmd_claim_coupon(args: argparse.Namespace) -> Dict[str, Any]:
    import tasks
    return tasks.claim_coupons(load_cookies(args), max_pages=args.max_pages,
                               delay_s=args.delay, dry_run=args.dry_run)


def cmd_follow(args: argparse.Namespace) -> Dict[str, Any]:
    cookies = load_cookies(args)
    cid = args.user_id or (cookies.get("heybox_id") if args.self_ else "")
    if not cid:
        raise RuntimeError("请提供 user_id")
    import tasks
    return tasks.follow_user(cookies, cid)


def cmd_delete_post(args: argparse.Namespace) -> Dict[str, Any]:
    link_id = args.link_id or extract_link_id(args.url or "")
    if not link_id:
        raise RuntimeError("请提供 --link-id 或帖子链接 --url")
    import tasks
    return tasks.delete_post(load_cookies(args), link_id)


def cmd_game_review(args: argparse.Namespace) -> Dict[str, Any]:
    import tasks
    return tasks.game_review(load_cookies(args), args.appid, args.score, args.text)


def cmd_rush(args: argparse.Namespace) -> Dict[str, Any]:
    """定时抢券（单次，有界窗口）。在开抢时刻由 Agent 定时器触发；本命令不等待开抢时刻。"""
    import tasks
    targets = [t for t in (args.targets or "").split(",") if t.strip()] or None
    return tasks.rush_coupons(load_cookies(args), window_seconds=args.window_seconds,
                              interval=args.interval, parallel=args.parallel,
                              prewarm=args.prewarm, targets=targets, dry_run=args.dry_run)


def cmd_roll(args: argparse.Namespace) -> Dict[str, Any]:
    """0 元抽奖（单次）：发现进行中活动 → 自动做可做任务 → 参与。"""
    import tasks
    award_ids = [a for a in (args.award_ids or "").split(",") if a.strip()] or None
    return tasks.roll_awards(load_cookies(args), max_awards=args.max_awards,
                             auto_join=not args.no_join, auto_tasks=not args.no_tasks,
                             dry_run=args.dry_run, award_ids=award_ids)


def cmd_browser_login(args: argparse.Namespace) -> Dict[str, Any]:
    """打开真实浏览器（桌面）供人工登录，登录后自动读 Cookie 并保存。"""
    import browser_login
    rc_argv = ["--platform", "heybox", "--port", str(args.port), "--timeout", str(args.timeout)]
    if args.chrome:
        rc_argv += ["--chrome", args.chrome]
    if args.profile:
        rc_argv += ["--profile", args.profile]
    if args.headless:
        rc_argv += ["--headless"]
    rc = browser_login.main(rc_argv)
    return {"ok": rc == 0, "config": browser_login.PLATFORMS["heybox"]["config"]}


def cmd_doctor(args: argparse.Namespace) -> Dict[str, Any]:
    """网络/接口自检：逐一探测关键域名与扫码接口，给出可执行的排障建议。

    典型排障：
      · 连接被重置(WinError 10054)/超时 → 本机网络或代理问题；`--proxy system` 或指定的代理通常可解决。
      · 扫码接口返回 200 且含 qr_url → 接口正常；若仍扫不出，问题不在接口而在网络/设备。
    """
    import socket
    import ssl
    checks: List[Dict[str, Any]] = []
    # 走与请求相同的路径探测（--proxy 非空时经代理，否则直连），避免「socket 直连通、实际请求走代理失败」的误判。
    for host in ("api.xiaoheihe.cn", "www.xiaoheihe.cn"):
        entry: Dict[str, Any] = {"target": f"{host}:443"}
        try:
            t0 = time.time()
            req = urllib.request.Request(f"https://{host}/", headers={"User-Agent": DEFAULT_UA}, method="HEAD")
            with _open(req, 5) as resp:  # noqa: F841 — 仅验证 TLS 握手与可达
                pass
            entry.update(ok=True, ms=int((time.time() - t0) * 1000))
        except urllib.error.HTTPError as exc:  # 4xx/5xx 也说明可达
            entry.update(ok=True, ms=int((time.time() - t0) * 1000), note=f"HTTP {exc.code}")
        except urllib.error.URLError as exc:
            entry.update(ok=False, error=f"网络错误: {exc.reason}")
        except Exception as exc:
            entry.update(ok=False, error=f"{type(exc).__name__}: {exc}")
        checks.append(entry)

    # 再打一次扫码接口，验证签名链路 + 是否返回 qr_url
    api: Dict[str, Any] = {}
    try:
        payload = http_get(PATH_QRCODE, sign_params(PATH_QRCODE, dict(WEB_CLIENT_PARAMS)))
        qr = ((payload.get("result") or {}) if isinstance(payload, dict) else {}).get("qr_url")
        api = {"ok": bool(qr), "status": payload.get("status") if isinstance(payload, dict) else None,
               "has_qr_url": bool(qr)}
    except RuntimeError as exc:
        api = {"ok": False, "error": str(exc)}

    all_ok = all(c["ok"] for c in checks) and api.get("ok")
    advice = []
    if not all_ok:
        advice.append("网络不通/被重置：优先用 `--proxy system`（沿用环境代理）或 `--proxy http://host:port` 显式指定。")
        advice.append("可先在终端 `curl -I https://api.xiaoheihe.cn/account/get_qrcode_url/` 验证本机连通性。")
        advice.append("若本机确实无法直连小黑盒，可在自己电脑的浏览器登录后复制 Cookie 到 assets/config.json。")
    return {"ok": all_ok, "network": checks, "qrcode_api": api, "advice": advice}


def cmd_notify(args: argparse.Namespace) -> Dict[str, Any]:
    """单次拉取通知；持续监控交给 Agent 的定时器（本 skill 内部不 sleep/不循环）。

    `--cursor` 默认空串（首次调用即如此）：本命令总会回传 `next_cursor`，下次把该值带回
    `--cursor` 即做增量（只返回比游标更新的条目）。"""
    import notify
    cursor = getattr(args, "cursor", "") or ""
    return notify.fetch(load_cookies(args), kind=args.kind, offset=args.offset,
                        limit=args.limit, cursor=cursor)


def cmd_publish(args: argparse.Namespace) -> Dict[str, Any]:
    """发布帖子（写请求，需登录 Cookie）。text 为正文，title 为标题。"""
    cookies = load_cookies(args)
    if not cookies:
        raise RuntimeError("发帖需要登录 Cookie（--cookie 或 assets/config.json）")
    text_blocks = json.dumps([{"type": "text", "text": args.text}], ensure_ascii=False)
    data = {"title": args.title, "text": text_blocks, "desc": args.text}
    if args.topic_ids:
        data["topic_ids"] = args.topic_ids
    params = write_params(PATH_PUBLISH, {"h_src": ""}, device_id=args.device_id)
    payload = http_post(PATH_PUBLISH, params, data, cookies=cookies, referer=WEB_BASE + "/")
    if isinstance(payload, dict) and payload.get("status") not in ("", "ok", None):
        raise RuntimeError(f"发帖失败: {payload.get('msg')}")
    return {"ok": True, "title": args.title, "result": payload.get("result") if isinstance(payload, dict) else None}


def cmd_price_history(args: argparse.Namespace) -> Dict[str, Any]:
    params = sign_params(PATH_PRICE_HISTORY, {
        **WEB_CLIENT_PARAMS,
        "appid": str(args.appid),
        "platf": "steam",
        "cc": args.country,
        "days": str(args.days),
    })
    payload = http_get(PATH_PRICE_HISTORY, params,
                       referer=f"{WEB_BASE}/app/topic/game/pc/{args.appid}")
    payload = _status_guard(payload)
    return {"steam_appid": args.appid, **parse_price_history(payload)}


def _login_mod():
    import login
    return login


def cmd_login_qrcode(args: argparse.Namespace) -> Dict[str, Any]:
    """获取扫码登录二维码，并输出可扫图（fmt: png[默认]/svg/text）。"""
    mod = _login_mod()
    info = mod.start_qr()
    if getattr(args, "render", True):
        mod.render_qr(info["qr_content"], args.fmt)
    return info


def cmd_login_wait(args: argparse.Namespace) -> Dict[str, Any]:
    """输出二维码后持续轮询，成功则保存 Cookie 到 assets/config.json。"""
    mod = _login_mod()
    info = mod.start_qr()
    mod.render_qr(info["qr_content"], args.fmt)
    deadline = time.time() + info["ttl"]
    last = None
    jar = dict(info.get("cookies") or {})  # 二维码下发时的会话 Cookie（qr 请求 Set-Cookie）
    while time.time() < deadline:
        state, payload = mod.poll_state(info["poll_params"], cookies=jar)
        jar = dict(payload.get("_cookies") or jar)  # 合并本轮新 Set-Cookie
        if state != last:
            print(f"[登录状态] {state}", file=sys.stderr)
            last = state
        if state == "success":
            cookies = mod.extract_credentials(payload)
            # 至少要有会话身份字段才认为登录可用；只拿到 heybox_id 通常不够
            if not cookies:
                return {"status": "success", "saved": False,
                        "note": "登录成功但响应未含 Cookie，请在浏览器复制 Cookie 到 config.json"}
            path = _default_config_cookie_path()
            mod.save_cookies(cookies, path)
            return {"status": "success", "saved": True, "config": path,
                    "cookies_keys": sorted(cookies)}
        if state in ("expired", "failed"):
            return {"status": state, "saved": False}
        time.sleep(getattr(args, "interval", 2.0))
    return {"status": "timeout", "saved": False}


def cmd_permission(args: argparse.Namespace) -> Dict[str, Any]:
    """检查当前 Cookie 的登录态。"""
    cookies = load_cookies(args)
    if not cookies:
        return {"logged_in": False, "reason": "未提供 Cookie"}
    # 带登录 Cookie 时用真实 heybox_id，而不是游客的 -1
    hid = (cookies.get("user_heybox_id") or cookies.get("heybox_id") or "-1")
    params = sign_params(PATH_PERMISSION, {**WEB_CLIENT_PARAMS, "heybox_id": str(hid)})
    try:
        payload = http_get(PATH_PERMISSION, params, cookies=cookies)
    except RuntimeError as exc:
        return {"logged_in": False, "reason": str(exc)}
    # permission 接口返回的是权限扁平对象（如 post_comment_permission/bbs_upload_video_permission），
    # 有任一写权限为 1 即视为登录态有效；登录/游客可据此区分。
    body = payload.get("result") if isinstance(payload.get("result"), dict) else payload
    body = body if isinstance(body, dict) else {}
    perm_keys = [k for k in body if k.endswith("_permission") and isinstance(body.get(k), int)]
    granted = any(body.get(k) == 1 for k in perm_keys)
    return {"logged_in": granted,
            "heybox_id": hid,
            "permissions_granted": sorted(k for k in perm_keys if body.get(k) == 1)}


# ────────────────────────────────────────────────────────────────────────────
# CLI
# ────────────────────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="heybox_client.py",
        description="小黑盒 Web/App 接口客户端（纯标准库，零依赖）",
    )
    # 全局选项同时允许放在子命令前后（父解析器 + SUPPRESS 默认值，避免子命令覆盖）。
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="结构化 JSON 输出（默认）")
    common.add_argument("--plain", action="store_true", default=argparse.SUPPRESS, help="简洁人读输出")
    common.add_argument("--cookie", default=argparse.SUPPRESS, help="Cookie 字符串（优先级最高）")
    common.add_argument("--cookie-file", dest="cookie_file", default=argparse.SUPPRESS,
                        help="含 cookie / cookies 字段的 JSON 文件")
    common.add_argument("--proxy", default=argparse.SUPPRESS,
                        help="代理：http://host:port，或 system 用环境变量代理；默认直连")

    parser.add_argument("--json", action="store_true", default=True, help="结构化 JSON 输出（默认）")
    parser.add_argument("--plain", action="store_true", help="简洁人读输出")
    parser.add_argument("--cookie", help="Cookie 字符串（优先级最高）")
    parser.add_argument("--cookie-file", dest="cookie_file", help="含 cookie / cookies 字段的 JSON 文件")
    parser.add_argument("--proxy", help="代理：http://host:port，或 system 用环境变量代理；默认直连")
    sub = parser.add_subparsers(dest="command", required=True)

    # 让每个子命令也能接受全局选项（放在子命令之后时）。
    def add_sub(name, **kw):
        return sub.add_parser(name, parents=[common], **kw)

    p = add_sub("post", help="解析帖子：图片 / 视频 / 正文")
    p.add_argument("--url", help="分享链接或带 link_id 的接口链接")
    p.add_argument("--link-id", dest="link_id", help="帖子 link_id（与 --url 二选一）")
    p.set_defaults(func=cmd_post)

    p = add_sub("search", help="搜索游戏")
    p.add_argument("keyword", help="游戏名")
    p.set_defaults(func=cmd_search)

    p = add_sub("price-regions", help="全球区价")
    p.add_argument("appid", type=int)
    p.set_defaults(func=cmd_price_regions)

    p = add_sub("price-history", help="历史价格（史低）")
    p.add_argument("appid", type=int)
    p.add_argument("--country", default="cn")
    p.add_argument("--days", type=int, default=720)
    p.set_defaults(func=cmd_price_history)

    p = add_sub("feed", help="推荐流 / 分区帖子流")
    p.add_argument("--topic", default="", help="分区 topic_id；留空为首页推荐")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--lastval", default="")
    p.add_argument("--device-id", dest="device_id", default="")
    p.set_defaults(func=cmd_feed)

    p = add_sub("topics", help="分区目录")
    p.add_argument("--device-id", dest="device_id", default="")
    p.set_defaults(func=cmd_topics)

    p = add_sub("game", help="游戏详情")
    p.add_argument("--steam-appid", dest="steam_appid", type=int, default=0)
    p.add_argument("--game-id", dest="game_id", type=int, default=0, help="主机条目编号")
    p.add_argument("--device-id", dest="device_id", default="")
    p.set_defaults(func=cmd_game)

    p = add_sub("user", help="用户主页信息")
    p.add_argument("user_id")
    p.add_argument("--device-id", dest="device_id", default="")
    p.set_defaults(func=cmd_user)

    p = add_sub("comments", help="帖子评论列表")
    p.add_argument("--url")
    p.add_argument("--link-id", dest="link_id", default="")
    p.add_argument("--device-id", dest="device_id", default="")
    p.set_defaults(func=cmd_comments)

    p = add_sub("comment", help="发表评论 / 回复（需登录 Cookie）")
    p.add_argument("--url")
    p.add_argument("--link-id", dest="link_id", default="")
    p.add_argument("--text", required=True, help="评论内容")
    p.add_argument("--reply-id", dest="reply_id", default="", help="回复某条评论时传其 id")
    p.add_argument("--device-id", dest="device_id", default="")
    p.set_defaults(func=cmd_comment_create)

    p = add_sub("publish", help="发布图文帖（需登录 Cookie）")
    p.add_argument("--title", required=True)
    p.add_argument("--text", required=True, help="正文")
    p.add_argument("--topic-ids", dest="topic_ids", default="", help="逗号分隔的分区 id")
    p.add_argument("--device-id", dest="device_id", default="")
    p.set_defaults(func=cmd_publish)

    # ── 任务 / 营销（需登录 Cookie）──
    p = add_sub("sign", help="每日签到（需登录）")
    p.set_defaults(func=cmd_sign)

    p = add_sub("tasks", help="任务列表 / 当前 H 币（需登录）")
    p.set_defaults(func=cmd_task_list)

    p = add_sub("claim-coupon", help="领取可领券（需登录；营销自动化）")
    p.add_argument("--max-pages", dest="max_pages", type=int, default=50)
    p.add_argument("--delay", type=float, default=0.3, help="每张券间隔秒")
    p.add_argument("--dry-run", dest="dry_run", action="store_true", help="只列出可领券，不真正领取")
    p.set_defaults(func=cmd_claim_coupon)

    p = add_sub("follow", help="关注用户（需登录）")
    p.add_argument("user_id", nargs="?", default="", help="目标用户 id；省略且带 --self 则关注自己")
    p.add_argument("--self", dest="self_", action="store_true", help="关注当前登录账号自己")
    p.set_defaults(func=cmd_follow)

    p = add_sub("delete-post", help="删除自己的帖子（需登录）")
    p.add_argument("--url")
    p.add_argument("--link-id", dest="link_id", default="")
    p.set_defaults(func=cmd_delete_post)

    p = add_sub("game-review", help="发游戏评价帖（需登录）")
    p.add_argument("--appid", required=True)
    p.add_argument("--score", type=int, default=5, help="评分 1-10")
    p.add_argument("--text", required=True)
    p.set_defaults(func=cmd_game_review)

    p = add_sub("rush", help="定时抢券·单次有界窗口（开抢时刻由 Agent 定时器触发）")
    p.add_argument("--targets", default="", help="逗号分隔 act_id:pool_id；省略则自动发现限时券")
    p.add_argument("--window-seconds", dest="window_seconds", type=float, default=5.0)
    p.add_argument("--interval", type=float, default=0.25)
    p.add_argument("--parallel", type=int, default=6)
    p.add_argument("--prewarm", type=float, default=0.0, help="窗口前预热秒数（≤30，不做分钟级等待）")
    p.add_argument("--dry-run", dest="dry_run", action="store_true")
    p.set_defaults(func=cmd_rush)

    p = add_sub("roll", help="0 元抽奖·单次（发现活动→自动做可做任务→参与）")
    p.add_argument("--award-ids", dest="award_ids", default="", help="逗号分隔 award_id；省略则自动发现")
    p.add_argument("--max-awards", dest="max_awards", type=int, default=10)
    p.add_argument("--no-join", dest="no_join", action="store_true", help="只做任务不参与")
    p.add_argument("--no-tasks", dest="no_tasks", action="store_true", help="只参与不做任务")
    p.add_argument("--dry-run", dest="dry_run", action="store_true")
    p.set_defaults(func=cmd_roll)

    p = add_sub("doctor", help="网络/接口自检（登录不了先跑它）")
    p.set_defaults(func=cmd_doctor)

    p = add_sub("notify", help="单次拉取通知（@ 提及 / 评论回复；需登录，调用方显式使用）")
    p.add_argument("--kind", choices=["reply", "mention"], default="reply")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--cursor", default="", help="上次返回的 next_cursor，用于只取新增通知")
    p.set_defaults(func=cmd_notify)

    p = add_sub("login-qrcode", help="获取扫码登录二维码（输出可扫图）")
    p.add_argument("--fmt", default="png", choices=["png", "svg", "text"],
                   help="输出格式：png 写 heybox_login_qr.png；text 为终端字符画")
    p.add_argument("--no-render", dest="render", action="store_false", help="只返回二维码内容，不渲染")
    p.set_defaults(func=cmd_login_qrcode, render=True)

    p = add_sub("browser-login", help="打开真实浏览器登录并自动保存 Cookie（桌面环境，最稳）")
    p.add_argument("--chrome", default="", help="Chrome 可执行文件（默认自动查找）")
    p.add_argument("--port", type=int, default=9334)
    p.add_argument("--profile", default="", help="用户数据目录（可复用已登录 profile）")
    p.add_argument("--headless", action="store_true", help="无头模式（仅复用已登录 profile）")
    p.add_argument("--timeout", type=int, default=600)
    p.set_defaults(func=cmd_browser_login)

    p = add_sub("login-wait", help="扫码并轮询，成功后自动保存 Cookie")
    p.add_argument("--fmt", default="text", choices=["png", "svg", "text"], help="二维码输出格式")
    p.add_argument("--interval", type=float, default=2.0, help="轮询间隔秒")
    p.set_defaults(func=cmd_login_wait)

    p = add_sub("permission", help="检查登录态")
    p.set_defaults(func=cmd_permission)

    return parser


def _render_plain(command: str, data: Dict[str, Any]) -> str:
    if command == "post":
        lines = [f"标题: {data['title']}", f"作者: {data['author']}",
                 f"链接: {data['url']}", f"正文: {data['description'][:120]}",
                 f"图片: {len(data['images'])} 张",
                 f"视频: {'有' if data['video'] else '无'}"]
        return "\n".join(lines)
    if command == "search":
        return "\n".join(f"{i+1}. {it['name']} (appid={it['steam_appid']}, 平台={','.join(it['platforms'])})"
                         for i, it in enumerate(data.get("items", [])))
    if command == "price-regions":
        return "\n".join(f"{r['name']}({r['cc']}): ¥{r['current']} 原价 ¥{r.get('initial')} 折扣 {r.get('discount')}"
                         for r in data.get("regions", []))
    if command == "feed":
        return "\n".join(f"- [{p['link_id']}] {p['title'] or p['content'][:40]}  by {p['author']}  ❤{p['like']}"
                         for p in data.get("posts", []))
    if command == "topics":
        return "\n".join(f"- {t['topic_id']}: {t['name']}" for t in data.get("topics", []))
    if command == "game":
        g = data
        return "\n".join([f"游戏: {g['name']}  (appid={g.get('steam_appid')})",
                          f"平台: {','.join(g.get('platforms') or [])}", f"评分: {g.get('score')}",
                          f"价格: {g.get('price')}", f"简介: {g['description'][:160]}"])
    if command == "user":
        return "\n".join([f"用户: {data['nickname']} ({data['user_id']})",
                          f"关注 {data['follows']} / 粉丝 {data['fans']}", f"签名: {data['signature']}"])
    if command == "comments":
        return "\n".join(f"- {c['author']}: {c['content']}  (❤{c['like']})" for c in data.get("comments", []))
    return json.dumps(data, ensure_ascii=False, indent=2)


def main(argv: Optional[List[str]] = None) -> int:
    global _PROXY
    args = build_parser().parse_args(argv)
    _PROXY = getattr(args, "proxy", "") or ""
    try:
        data = args.func(args)
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    if args.plain:
        print(_render_plain(args.command, data))
    else:
        print(json.dumps({"ok": True, "command": args.command, "data": data}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
