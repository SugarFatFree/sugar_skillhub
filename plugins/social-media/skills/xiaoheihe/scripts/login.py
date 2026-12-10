"""
login.py — 小黑盒扫码登录闭环：拿二维码 → 输出可扫图（PNG/终端字符画/SVG）→ 轮询状态 →
成功后把 Cookie 写入 assets/config.json。

日志只记录「等待扫码 / 已扫码待确认 / 成功 / 过期」等结论，不打印 Cookie 明文。
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
from typing import Any, Dict, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heybox_client as hb  # noqa: E402

# 二维码渲染用纯标准库编码器（同时供 xiaohongshu 使用，复制一份到本 skill 的 lib）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import qrcode_svg  # noqa: E402

DEFAULT_TTL_S = 120
POLL_INTERVAL_S = 2.0


def start_qr() -> Dict[str, Any]:
    """请求登录二维码；返回二维码内容、轮询参数、有效期。"""
    payload = hb.http_get(hb.PATH_QRCODE, hb.sign_params(hb.PATH_QRCODE, dict(hb.WEB_CLIENT_PARAMS)))
    if not isinstance(payload, dict):
        raise RuntimeError("二维码响应格式无效")
    body = payload.get("result") or payload.get("data") or payload
    qr_url = str(body.get("qr_url") or body.get("qrcode") or body.get("url") or "")
    if not qr_url:
        raise RuntimeError(f"二维码响应缺少 qr_url: {json.dumps(payload, ensure_ascii=False)[:200]}")
    poll = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(qr_url).query, keep_blank_values=True))
    ttl = _ttl(body)
    return {"qr_content": qr_url, "poll_params": poll, "ttl": ttl}


def _ttl(body: Dict[str, Any]) -> int:
    try:
        exp = float(body.get("expire") or body.get("expires_in") or body.get("ttl") or DEFAULT_TTL_S)
    except (TypeError, ValueError):
        exp = DEFAULT_TTL_S
    if exp > 10_000_000_000:
        exp = exp - time.time()
    return max(10, min(int(exp), 600))


def poll_state(poll_params: Dict[str, str]) -> Tuple[str, Dict[str, Any]]:
    """轮询一次扫码状态：返回 (状态, 原响应)。状态 ∈ wait/scanned/success/expired/failed/unknown。"""
    params = hb.sign_params(hb.PATH_QR_STATE, {**hb.WEB_CLIENT_PARAMS, **poll_params})
    payload = hb.http_get(hb.PATH_QR_STATE, params)
    body = (payload.get("result") or payload.get("data") or {}) if isinstance(payload, dict) else {}
    return _map_state(body), payload


def _map_state(body: Dict[str, Any]) -> str:
    state = str(body.get("state") or body.get("status") or body.get("qr_state") or "").strip().lower()
    err = str(body.get("error") or "").strip().lower()
    msg = str(body.get("error_msg") or body.get("message") or body.get("msg") or "").strip()
    if state in ("2", "success", "confirmed") or err in ("ok", "success"):
        return "success"
    if state in ("1", "scanned", "confirm") or err in ("ready", "scanned"):
        return "scanned"
    if state in ("3", "expired") or "过期" in msg or "expire" in err:
        return "expired"
    if state == "-1" or err == "failed":
        return "failed"
    if err == "wait" or state in ("0", "waiting", "waiting_scan", ""):
        return "wait"
    return "unknown"


def extract_credentials(payload: Dict[str, Any]) -> Dict[str, str]:
    """登录成功响应 → Cookie 字典（从正文 result/user 等容器里挑 pkey / heybox_id 等）。"""
    body = (payload.get("result") or payload.get("data") or payload) if isinstance(payload, dict) else {}
    containers = [body] + [body[k] for k in ("user", "account", "profile", "account_detail")
                           if isinstance(body.get(k), dict)]

    def pick(*keys: str) -> str:
        for c in containers:
            for k in keys:
                v = c.get(k)
                if v not in (None, ""):
                    return str(v)
        return ""

    cookies: Dict[str, str] = {}
    if isinstance(body.get("cookies"), dict):
        cookies.update({str(k): str(v) for k, v in body["cookies"].items()})
    for name, aliases in (("pkey", ("pkey", "user_pkey")),
                          ("heybox_id", ("heybox_id", "heyboxid", "user_id", "userid")),
                          ("x_xhh_tokenid", ("x_xhh_tokenid",))):
        if not cookies.get(name):
            v = pick(*aliases)
            if v:
                cookies[name] = v
    return cookies


def save_cookies(cookies: Dict[str, str], path: str) -> None:
    """把 Cookie 写入 assets/config.json（合并已有字段）。"""
    data: Dict[str, Any] = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
    data["cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def render_qr(qr_content: str, fmt: str) -> None:
    """把二维码内容输出为 PNG / SVG / 终端字符画（fmt ∈ png/svg/text）。"""
    matrix = qrcode_svg.make_matrix(qr_content, ec="L")  # L：码点更疏、更易扫（登录 URL 较长）
    if fmt == "text":
        print(qrcode_svg.to_text(matrix))
    elif fmt == "svg":
        print(qrcode_svg.to_svg(matrix))
    else:  # png：写文件到当前目录
        path = os.path.join(os.getcwd(), "heybox_login_qr.png")
        with open(path, "wb") as fh:
            fh.write(qrcode_svg.to_png(matrix))
        print(path)
