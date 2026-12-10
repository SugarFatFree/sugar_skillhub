"""
login.py — 小红书 Web 登录：扫码（qrcode/create + status 轮询）与手机号验证码（send_code）。

均基于 lib/session.py 的签名会话；成功后把 Cookie 写入 assets/config.json。
日志只记录状态结论，不打印 Cookie / 验证码明文。
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, Optional, Tuple

from . import qrcode_svg
from .session import XhsSession

# 扫码状态码：0 待扫码 / 1 已扫码待确认 / 2 成功 / 3 过期 / 4 取消（据公开实现，随改版可能变化）
QR_STATE_MAP = {0: "wait", 1: "scanned", 2: "success", 3: "expired", 4: "cancelled"}


def _data(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, dict):
        d = payload.get("data")
        if isinstance(d, dict):
            return d
    return {}


def start_qr(session: XhsSession) -> Dict[str, Any]:
    """创建扫码登录会话；返回 qr_id / code / 二维码 URL。"""
    resp = session.request("POST", "/api/sns/web/v1/login/qrcode/create", data={"qr_type": 1})
    d = _data(resp)
    qr_id = d.get("qr_id")
    code = d.get("code")
    url = d.get("url")
    if not qr_id or not code or not url:
        raise RuntimeError(f"二维码创建失败: {json.dumps(resp, ensure_ascii=False)[:200]}")
    return {"qr_id": str(qr_id), "code": str(code), "qr_content": url}


def poll_qr(session: XhsSession, qr_id: str, code: str) -> str:
    """轮询一次扫码状态：wait/scanned/success/expired/cancelled/unknown。"""
    resp = session.request("GET", "/api/sns/web/v1/login/qrcode/status",
                           params={"qr_id": qr_id, "code": code})
    d = _data(resp)
    status = d.get("code_status")
    try:
        status = int(status)
    except (TypeError, ValueError):
        return "unknown"
    return QR_STATE_MAP.get(status, "unknown")


def login_cookies(session: XhsSession) -> Dict[str, str]:
    """登录成功后当前会话持有的 Cookie（a1 / web_session 等）。"""
    return dict(session.cookies)


def send_code(session: XhsSession, phone: str, zone: str = "86") -> Any:
    """发送短信验证码（手机号登录第一步）。"""
    return session.request("GET", "/api/sns/web/v2/login/send_code",
                           params={"phone": phone, "zone": zone, "type": "login"})


def login_with_code(session: XhsSession, phone: str, code: str, zone: str = "86") -> Any:
    """验证码登录：提交 phone + code 换取登录 Cookie（web 端接口 `/api/sns/web/v1/login/code`）。

    实测该路径存在（无效验证码返回业务错误 -101，而非 404）；服务端可能进一步要求 `mobile_token`
    （由人机验证 vc/send→vc/check 产出），届时需先走验证流程。
    """
    last_err = None
    for path in ("/api/sns/web/v1/login/code", "/api/sns/web/v2/login/code"):
        try:
            resp = session.request("POST", path,
                                   data={"phone": phone, "zone": zone, "code": code, "type": "login"})
            # 业务失败（code != 0）时保持响应返回，由调用方判断
            return resp
        except Exception as exc:  # 404 等路径不存在时尝试下一个
            last_err = exc
            continue
    raise last_err


# ── 渲染 / 持久化 ───────────────────────────────────────────────────────────


def render_qr(qr_content: str, fmt: str, out_dir: Optional[str] = None) -> str:
    """输出二维码（png 写文件并返回路径；text/svg 打印并返回空串）。

    登录 URL 较长，默认用 ec="L"：版本更小、码点更疏，手机/解码器更易识别（冗余仍足够）。
    """
    matrix = qrcode_svg.make_matrix(qr_content, ec="L")
    if fmt == "text":
        print(qrcode_svg.to_text(matrix))
        return ""
    if fmt == "svg":
        print(qrcode_svg.to_svg(matrix))
        return ""
    path = os.path.join(out_dir or os.getcwd(), "xhs_login_qr.png")
    with open(path, "wb") as fh:
        fh.write(qrcode_svg.to_png(matrix))
    print(path)
    return path


def save_cookies(cookies: Dict[str, str], path: str) -> None:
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
