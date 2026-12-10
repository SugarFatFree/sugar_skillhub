#!/usr/bin/env python3
"""
browser_login.py — 打开真实浏览器（系统 Chrome/Chromium）让用户人工登录，登录后自动取出 Cookie 并写入 config。

为什么需要浏览器：小红书的网页登录/扫码常被平台强制人机验证（461/471/300012），纯 HTTP 无法代替
「真人在浏览器里完成验证」。本脚本用**零依赖**方式实现：subprocess 启动系统 Chrome（带调试端口），
再用标准库 socket 走 CDP（Chrome DevTools Protocol）读取 Cookie（含 httpOnly 的 web_session）。

用法（桌面环境，有图形界面）：
  python3 scripts/browser_login.py --platform xhs                 # 打开小红书官网，登录后自动保存
  python3 scripts/browser_login.py --platform heybox              # 打开小黑盒官网
  python3 scripts/browser_login.py --platform xhs --profile ~/.xhs-login   # 复用登录过的 profile
  # 你也可以自己先启动 Chrome（带 --remote-debugging-port=9333），再：
  python3 scripts/browser_login.py --platform xhs --port 9333 --attach

要点：
- 会弹出真实 Chrome 窗口，请在其中**手动完成登录/验证**（扫码、滑块、手机验证码都行）。
- 脚本每 2 秒读取一次 Cookie，检测到登录态（小红书 web_session / 小黑盒 pkey）后自动保存到
  assets/config.json 并退出（会自动关闭它自己开的浏览器）。
- 无图形界面的服务器请用 --headless（但那样你无法交互，仅用于复用一个已登录的 profile）。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.request

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

PLATFORMS = {
    "xhs": {
        "login_url": "https://www.xiaohongshu.com/",
        "domains": ("xiaohongshu.com",),
        "need": ("web_session",),
        "config": os.path.join(_ROOT, "assets", "config.json"),
        "save": "xhs",
    },
    "heybox": {
        "login_url": "https://www.xiaoheihe.cn/",
        "domains": ("xiaoheihe.cn",),
        "need": ("pkey",),
        "config": os.path.normpath(os.path.join(_ROOT, "..", "xiaoheihe", "assets", "config.json")),
        "save": "heybox",
    },
}


# ── 最小 WebSocket 客户端（仅够 CDP 用）─────────────────────────────────────


class WS:
    def __init__(self, url: str) -> None:
        assert url.startswith("ws://")
        rest = url[5:]
        hostport, _, path = rest.partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host, int(port or 80)), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            (f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
             f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
             f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self._buf = b""

    def _send_frame(self, opcode: int, data: bytes) -> None:
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        n = len(data)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        header += mask
        self.sock.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def send(self, obj) -> None:
        self._send_frame(0x1, json.dumps(obj).encode())

    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("ws closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def recv_json(self):
        # 处理分片/控制帧：返回一条完整文本消息（JSON）
        message = b""
        while True:
            b1, b2 = self._read_exact(2)
            fin = b1 & 0x80
            opcode = b1 & 0x0F
            masked = b2 & 0x80
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else b"\x00\x00\x00\x00"
            payload = self._read_exact(ln)
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x9:  # ping → pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0x8:  # close
                raise ConnectionError("ws closed by peer")
            if opcode in (0x1, 0x0):
                message += payload
                if fin:
                    return json.loads(message.decode("utf-8", "replace"))

    def call(self, mid: int, method: str, params=None, timeout: float = 15.0):
        self.send({"id": mid, "method": method, "params": params or {}})
        end = time.time() + timeout
        while time.time() < end:
            msg = self.recv_json()
            if msg.get("id") == mid:
                return msg
        return {}


# ── Chrome / CDP 编排 ───────────────────────────────────────────────────────


def find_chrome(explicit: str = "") -> str:
    for cand in (explicit, os.environ.get("CHROME_BIN", ""),
                 "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                 "/usr/bin/google-chrome", "/opt/google/chrome/chrome"):
        if cand and (os.path.sep in cand or shutil.which(cand)):
            path = cand if os.path.sep in cand else shutil.which(cand)
            if path and os.path.exists(path):
                return path
    raise RuntimeError("找不到 Chrome/Chromium，请用 --chrome 指定可执行文件路径")


def has_display() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def launch_chrome(chrome: str, port: int, profile: str, url: str, headless: bool,
                  no_proxy: bool) -> subprocess.Popen:
    args = [chrome, f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
            "--no-first-run", "--no-default-browser-check", "--disable-dev-shm-usage"]
    if headless:
        args.append("--headless=new")
    if no_proxy:
        args.append("--no-proxy-server")
    args.append(url)
    # 不接管输出，避免阻塞
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_devtools(port: int, seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2):
                return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError(f"Chrome 调试端口 {port} 未就绪（可能被占用或无法启动）")


def page_ws(port: int) -> str:
    data = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5))
    pages = [t for t in data if t.get("type") == "page"]
    if not pages:
        raise RuntimeError("没有可用的页面 target")
    pages.sort(key=lambda t: 0 if t.get("url", "").startswith("http") else 1)
    return pages[0]["webSocketDebuggerUrl"]


def read_cookies(ws: WS, domains) -> dict:
    resp = ws.call(1, "Network.getAllCookies")
    cookies = resp.get("result", {}).get("cookies", [])
    out = {}
    for c in cookies:
        dom = c.get("domain", "")
        if any(d in dom for d in domains):
            out[c["name"]] = c["value"]
    return out


def save_cookies(platform: str, cookies: dict) -> str:
    info = PLATFORMS[platform]
    if info["save"] == "xhs":
        from lib import login as xlogin
        xlogin.save_cookies(cookies, info["config"])
    else:
        # 小黑盒：复用 heybox client 的 save（就是写 assets/config.json 的 cookie 字段）
        cfg = info["config"]
        data = {}
        if os.path.exists(cfg):
            try:
                with open(cfg, encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                data = {}
        data["cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        os.makedirs(os.path.dirname(cfg), exist_ok=True)
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        try:
            os.chmod(cfg, 0o600)
        except OSError:
            pass
    return info["config"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="打开真实浏览器登录并自动保存 Cookie（零依赖）")
    ap.add_argument("--platform", choices=list(PLATFORMS), default="xhs")
    ap.add_argument("--chrome", default="", help="Chrome 可执行文件（默认自动查找）")
    ap.add_argument("--port", type=int, default=9333, help="调试端口（attach 时连它）")
    ap.add_argument("--profile", default="", help="用户数据目录（默认临时目录，可复用已登录 profile）")
    ap.add_argument("--headless", action="store_true", help="无头（无图形界面时；但无法人工交互）")
    ap.add_argument("--attach", action="store_true", help="不启动 Chrome，连到已存在的 --port")
    ap.add_argument("--keep", action="store_true", help="保存后不关闭浏览器")
    ap.add_argument("--no-proxy", action="store_true", help="让 Chrome 忽略系统代理")
    ap.add_argument("--timeout", type=int, default=600, help="等待登录的最长秒数（默认 10 分钟）")
    args = ap.parse_args(argv)

    info = PLATFORMS[args.platform]
    if not args.headless and not has_display() and not args.attach:
        print(json.dumps({"ok": False, "error": "当前无图形界面（DISPLAY 为空），无法弹出可交互浏览器；"
                          "请在桌面环境运行，或改用 --headless 复用已登录 profile，或手动提供 Cookie"}, ensure_ascii=False),
              file=sys.stderr)
        return 2

    chrome_proc = None
    try:
        if not args.attach:
            chrome = find_chrome(args.chrome)
            profile = args.profile or f"/tmp/skill-browser-login-{args.platform}"
            chrome_proc = launch_chrome(chrome, args.port, profile, info["login_url"],
                                        args.headless, args.no_proxy)
        wait_devtools(args.port, 25)
        ws = WS(page_ws(args.port))
        ws.call(1, "Network.enable")
        print(f"[browser_login] 已打开 {info['login_url']} —— 请在浏览器中完成登录/验证，等待中…", file=sys.stderr)
        deadline = time.time() + args.timeout
        last = None
        while time.time() < deadline:
            cookies = read_cookies(ws, info["domains"])
            have = all(cookies.get(k) for k in info["need"])
            state = "logged_in" if have else "waiting"
            if state != last:
                print(f"[browser_login] {state}", file=sys.stderr)
                last = state
            if have:
                cfg = save_cookies(args.platform, cookies)
                print(json.dumps({"ok": True, "saved": cfg, "keys": sorted(cookies)}, ensure_ascii=False))
                return 0
            time.sleep(2)
        print(json.dumps({"ok": False, "error": "等待登录超时"}, ensure_ascii=False), file=sys.stderr)
        return 1
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        return 1
    finally:
        if chrome_proc is not None and not args.keep:
            try:
                chrome_proc.terminate()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
