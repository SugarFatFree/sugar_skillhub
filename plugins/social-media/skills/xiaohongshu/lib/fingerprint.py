"""
fingerprint.py — 小红书 Web 指纹（fp）生成与序列化。

移植自 MIT 许可的 Cialle/RedCrack（见 references/credits.md）。
fp 字典是 x-s-common 的 b1 与 x-rap-param 的指纹载荷共同数据源；本模块做两件事：
  1. build_fingerprint(): 生成一份「看起来像真实浏览器」的指纹字典；
  2. serialize_payload(): 把指纹编排成 x-rap-param 所需的定长二进制记录，
     再按 fflate(gzip) 压缩 —— 必须与浏览器端字节一致，故使用 lib/fflate_py.py。
"""

from __future__ import annotations

import hashlib
import random
import secrets
import struct
import time
from typing import Any, Callable, Dict

from .fflate_py import gzip_sync

VAR88 = (
    "dc9cf1d927716ce4e2282c04a4d79d778c34ac7d8642496ab2a2ea2de0b5969b41874b79da271796784ca77cacb7a"
    "001ac425df6f2864375b7c04474443ba2ff441e162e24b33181561a057d9f12859d056ff9c8aabe50cd8082b20418"
    "9039c844973347fd57aa26e027531b10cd4c1d914bde1bb294814309a86dd604e507f7"
)

ORDER = [
    "Timestamp", "Xorkeyverifyvalue", "Uuid", "RequestHash",
    "PhantomjsV1", "PhantomjsV2", "ChromedriverV1", "ChromedriverV2", "ChromedriverV3",
    "ChromedriverV4", "CDPV1", "UndetectedChromeDriverV1", "PlayWrightV1", "PlayWrightV2",
    "PlayWrightV3", "CrawleeV1", "CefBrowserV1", "PuppteerV1", "SeleniumV1", "BrowserUseV1",
    "DrissionRunV1", "AnonymousReadyStateV1", "DrissionAutomationV1", "DrissionAutomationV2",
    "FieldAbnormal", "isStealthV1", "isCodeBeautify", "stealthJs",
    "MouseBaseX", "MouseBaseY", "MouseBaseTime", "MouseData",
    "TouchData", "KeyboardData", "WheelData", "FocusBaseTime", "FocusData", "VisibilityData",
    "WindowBaseWidth", "WindowBaseHeight", "WindowBaseTime", "WindowResizeData",
    "WheelIsTrusted", "SignCostTime",
    "HpIconCloseClick", "HpIconSearchClick", "HpIconInputClick", "HpChannelClick",
    "HpFilterClick", "HpCreatorTabClick",
]

TAG_ID = {
    "Timestamp": 1000, "Xorkeyverifyvalue": 1001, "Uuid": 1002, "RequestHash": 1003,
    "PhantomjsV1": 1051, "PhantomjsV2": 1052, "ChromedriverV1": 1053, "ChromedriverV2": 1054,
    "ChromedriverV3": 1055, "ChromedriverV4": 1056, "CDPV1": 1057, "UndetectedChromeDriverV1": 1058,
    "PlayWrightV1": 1059, "PlayWrightV2": 1060, "PlayWrightV3": 1061, "CrawleeV1": 1062,
    "CefBrowserV1": 1063, "PuppteerV1": 1064, "SeleniumV1": 1065, "DrissionRunV1": 1066,
    "AnonymousReadyStateV1": 1067, "DrissionAutomationV1": 1068, "DrissionAutomationV2": 1069,
    "BrowserUseV1": 1070, "isStealthV1": 1071, "isCodeBeautify": 1072, "stealthJs": 1073,
    "MouseBaseX": 1075, "MouseBaseY": 1076, "MouseBaseTime": 1077, "MouseData": 1078,
    "TouchData": 1082, "KeyboardData": 1084, "WheelData": 1088, "FocusBaseTime": 1089,
    "FocusData": 1090, "SignCostTime": 1091, "WindowBaseWidth": 1092, "WindowResizeData": 1093,
    "WindowBaseHeight": 1094, "WindowBaseTime": 1095, "WheelIsTrusted": 1096, "VisibilityData": 1097,
    "FieldAbnormal": 1100, "HpIconCloseClick": 1151, "HpIconSearchClick": 1152,
    "HpIconInputClick": 1153, "HpChannelClick": 1154, "HpFilterClick": 1155, "HpCreatorTabClick": 1156,
}

TYPE_BY_NAME = {
    "Timestamp": "u64", "Xorkeyverifyvalue": "u32", "Uuid": "bytes", "RequestHash": "u32",
    "MouseBaseX": "u32", "MouseBaseY": "u32", "MouseBaseTime": "u64", "MouseData": "bytes",
    "TouchData": "bytes", "KeyboardData": "bytes", "WheelData": "bytes",
    "FocusBaseTime": "u64", "FocusData": "bytes", "VisibilityData": "bytes",
    "WindowBaseWidth": "u32", "WindowResizeData": "bytes", "WindowBaseHeight": "u32",
    "WindowBaseTime": "u64", "SignCostTime": "bytes", "FieldAbnormal": "bytes",
}

INT_PACK = {
    "u8": (">HB", 0xFF),
    "u16": (">HH", 0xFFFF),
    "u32": (">HI", 0xFFFFFFFF),
    "u64": (">HQ", 0xFFFFFFFFFFFFFFFF),
}

# 渲染器候选（WebGL renderer 字段，按厂商分组后用 "|" 拆成 vendor/renderer）
_RENDERERS = [
    "Google Inc. (Intel)|ANGLE (Intel, Intel(R) UHD Graphics 620 (0x00003EA0) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (Intel)|ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x000046A8) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (AMD)|ANGLE (AMD, AMD Radeon RX 6600 (0x000073FF) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x0000250F) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce GTX 1650 (0x00001F82) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (Google)|ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero)), SwiftShader driver)",
]


# ── 纯 Python xxh32（无 xxhash 依赖时使用）────────────────────────────────────
_P1 = 0x9E3779B1
_P2 = 0x85EBCA77
_P3 = 0xC2B2AE3D
_P4 = 0x27D4EB2F
_P5 = 0x165667B1


def _rotl(x: int, r: int) -> int:
    return ((x << r) | (x >> (32 - r))) & 0xFFFFFFFF


def xxh32(data, seed: int = 0) -> int:
    """xxHash32 纯 Python 实现（与 xxhash.xxh32(...).intdigest() 等价；str 自动 UTF-8）。"""
    if isinstance(data, str):
        data = data.encode()
    n = len(data)
    i = 0
    if n >= 16:
        v1 = (seed + _P1 + _P2) & 0xFFFFFFFF
        v2 = (seed + _P2) & 0xFFFFFFFF
        v3 = seed & 0xFFFFFFFF
        v4 = (seed - _P1) & 0xFFFFFFFF

        def rnd(acc: int, val: int) -> int:
            acc = (acc + val * _P2) & 0xFFFFFFFF
            acc = _rotl(acc, 13)
            return (acc * _P1) & 0xFFFFFFFF

        while i <= n - 16:
            v1 = rnd(v1, int.from_bytes(data[i:i + 4], "little"))
            v2 = rnd(v2, int.from_bytes(data[i + 4:i + 8], "little"))
            v3 = rnd(v3, int.from_bytes(data[i + 8:i + 12], "little"))
            v4 = rnd(v4, int.from_bytes(data[i + 12:i + 16], "little"))
            i += 16
        h = (_rotl(v1, 1) + _rotl(v2, 7) + _rotl(v3, 12) + _rotl(v4, 18)) & 0xFFFFFFFF
    else:
        h = (seed + _P5) & 0xFFFFFFFF
    h = (h + n) & 0xFFFFFFFF
    while i <= n - 4:
        h = (h + int.from_bytes(data[i:i + 4], "little") * _P3) & 0xFFFFFFFF
        h = (_rotl(h, 17) * _P4) & 0xFFFFFFFF
        i += 4
    while i < n:
        h = (h + data[i] * _P5) & 0xFFFFFFFF
        h = (_rotl(h, 11) * _P1) & 0xFFFFFFFF
        i += 1
    h ^= h >> 15
    h = (h * _P2) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * _P3) & 0xFFFFFFFF
    h ^= h >> 16
    return h


# ── 指纹生成 ────────────────────────────────────────────────────────────────


def _weighted(options: list, weights: list) -> str:
    return str(random.choices(options, weights=weights, k=1)[0])


def _size() -> tuple:
    w, h = _weighted(["1366;768", "1600;900", "1920;1080", "2560;1440", "3840;2160"],
                     [0.25, 0.15, 0.35, 0.15, 0.08]).split(";")
    aw = int(w) - (int(_weighted([0, 30, 60, 80], [0.1, 0.4, 0.3, 0.2])))
    return w, h, str(aw), h


def build_fingerprint(user_agent: str, cookie_string: str = "") -> Dict[str, Any]:
    """生成一份浏览器指纹字典（字段含义见 references/xhs-web-api.md）。"""
    width, height, avail_w, avail_h = _size()
    vendor, renderer = random.choice(_RENDERERS).split("|")
    incognito = _weighted(["true", "false"], [0.95, 0.05])
    x78_y = random.randint(2350, 2450)
    return {
        "x1": user_agent,
        "x2": "false", "x3": "zh-CN",
        "x4": _weighted([16, 24, 30, 32], [0.05, 0.6, 0.05, 0.3]),
        "x5": _weighted([1, 2, 4, 8, 12, 16], [0.10, 0.25, 0.4, 0.2, 0.03, 0.01]),
        "x6": "24",
        "x7": f"{vendor},{renderer}",
        "x8": _weighted([2, 4, 6, 8, 12, 16, 24, 32], [0.1, 0.4, 0.2, 0.15, 0.08, 0.04, 0.02, 0.01]),
        "x9": f"{width};{height}",
        "x10": f"{avail_w};{avail_h}",
        "x11": "-480", "x12": "Asia/Hong_Kong",
        "x13": incognito, "x14": incognito, "x15": incognito,
        "x16": "false", "x17": "false", "x18": "un", "x19": "Win32", "x20": "",
        "x21": "PDF Viewer,Chrome PDF Viewer,Chromium PDF Viewer,Microsoft Edge PDF Viewer,WebKit built-in PDF",
        "x22": hashlib.md5(secrets.token_bytes(32)).hexdigest(),
        "x23": "false", "x24": "false", "x25": "false", "x26": "false", "x27": "false",
        "x28": "0,false,false", "x29": "4,7,8", "x30": "swf object not loaded",
        "x33": "0", "x34": "0", "x35": "0",
        "x36": str(random.randint(1, 20)),
        "x37": "0|0|0|0|0|0|0|0|0|1|0|0|0|0|0|0|0|0|1|0|0|0|0|0",
        "x38": "0|0|1|0|1|0|0|0|0|0|1|0|1|0|1|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0",
        "x39": 0, "x40": "0", "x41": "0", "x42": "3.5.4", "x43": "Canvas not supported",
        "x44": str(int(time.time() * 1000)),
        "x45": "__SEC_CAV__1-1-1-1-1|__SEC_WSA__|",
        "x46": "false", "x47": "1|0|0|0|0|0", "x48": "", "x49": "{list:[],type:}", "x50": "",
        "x51": "", "x52": "",
        "x53": hashlib.md5(secrets.token_bytes(32)).hexdigest(),
        "x54": "11311144241322244122",
        "x55": "380,380,360,400,380,400,420,380,400,400,360,360,440,420",
        "x56": f"{vendor}|{renderer}|{hashlib.md5(secrets.token_bytes(32)).hexdigest()}|35",
        "x57": cookie_string,
        "x58": "180", "x59": "2", "x60": "63", "x61": "1348", "x62": "2047",
        "x63": "0", "x64": "0", "x65": "0",
        "x66": {"referer": "", "location": "https://www.xiaohongshu.com/explore", "frame": 0},
        "x67": "1|0", "x68": "0", "x69": "326|1292|30", "x70": ["location"],
        "x71": "true", "x72": "complete", "x73": "1191", "x74": "0|0|0",
        "x75": "Google Inc.", "x76": "true", "x77": "1|1|1|1|1|1|1|1|1|1",
        "x78": {"x": 0, "y": x78_y, "left": 0, "right": 290.828125, "bottom": x78_y + 18,
                "height": 18, "top": x78_y, "width": 290.828125,
                "font": "system-ui, -apple-system, \"Segoe UI\", Roboto, \"Microsoft Yahei\", sans-serif"},
        "x79": "144|599565058866", "x80": "1|[object FileSystemDirectoryHandle]",
        "x82": "_0x17a2|_0x1954", "x31": "124.04347527516074",
    }


def update_fingerprint(fp: Dict[str, Any], cookies: Dict[str, str], url: str) -> None:
    """每请求刷新会随访问变化的字段（时间戳、cookie、location）。"""
    fp.update({
        "x39": 0,
        "x44": f"{time.time() * 1000}",
        "x57": "; ".join(f"{k}={v}" for k, v in cookies.items()),
        "x66": {"referer": "https://www.xiaohongshu.com/explore", "location": url, "frame": 0},
    })


# ── 序列化（x-rap-param 载荷）────────────────────────────────────────────────


def _to_bytes(value: Any) -> bytes:
    if value is None:
        return b""
    if isinstance(value, (bytes, bytearray, list)):
        return bytes(value)
    if isinstance(value, str):
        return value.encode("latin1")
    raise TypeError(f"unsupported bytes value: {type(value)!r}")


def _pack_mouse(value: Dict[str, Any]) -> bytes:
    return b"".join(struct.pack(">hhHB", int(e.get("dx", 0)), int(e.get("dy", 0)),
                                int(e.get("dt", 0)) & 0xFFFF, int(e.get("type", 0)) & 0xFF)
                    for e in value.get("events", []))


def _pack_focus(value: Dict[str, Any]) -> bytes:
    return b"".join(struct.pack(">BH", int(e.get("type", 0)) & 0xFF, int(e.get("dt", 0)) & 0xFFFF)
                    for e in value.get("events", []))


def _pack_sign_cost(value: Dict[str, Any]) -> bytes:
    return struct.pack(">Hh", int(value["signCost"]) & 0xFFFF, int(value["transformCost"]))


_SPECIAL: Dict[str, Callable[[Dict[str, Any]], bytes]] = {
    "MouseData": _pack_mouse, "FocusData": _pack_focus, "SignCostTime": _pack_sign_cost,
}


def _pack_bytes_field(name: str, value: Any) -> bytes:
    packer = _SPECIAL.get(name)
    return packer(value) if packer and isinstance(value, dict) else _to_bytes(value)


def _xorkey_from_timestamp(ts: Any) -> bytes:
    return VAR88[xxh32(struct.pack(">Q", int(ts) & 0xFFFFFFFFFFFFFFFF)) % len(VAR88)].encode("latin1")


def _normalize_xorkey(xorkey: Any, ts: Any) -> bytes:
    if xorkey is None:
        return _xorkey_from_timestamp(ts)
    if isinstance(xorkey, str):
        return xorkey.encode("latin1")
    if isinstance(xorkey, int):
        return bytes([xorkey])
    return bytes(xorkey)


def _xor_repeating(data: bytes, key: bytes) -> bytes:
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def _build_record(name: str, value: Any) -> bytes:
    tag = TAG_ID[name]
    typ = TYPE_BY_NAME.get(name, "u8")
    if typ == "bytes":
        raw = _pack_bytes_field(name, value)
        return struct.pack(">HI", tag, len(raw)) + raw
    fmt, mask = INT_PACK[typ]
    return struct.pack(fmt, tag, int(value) & mask)


def build_fp_payload(uri: str, data: Any = None, now_ms: int = 0) -> bytes:
    """把一次请求对应的「指纹事件」编排为原始 payload（gzip 前）。"""
    if uri.startswith("https:"):
        uri = uri[6:]
    if data is not None:
        uri = uri + json_dumps_compact(data)
    now_ms = now_ms - random.randint(10, 100)

    fp: Dict[str, Any] = {
        "AnonymousReadyStateV1": 0, "BrowserUseV1": 0, "CDPV1": 0, "CefBrowserV1": 0,
        "ChromedriverV1": 0, "ChromedriverV2": 0, "ChromedriverV3": 0, "ChromedriverV4": 0,
        "CrawleeV1": 0, "DrissionAutomationV1": 0, "DrissionAutomationV2": 0, "DrissionRunV1": 0,
        "FieldAbnormal": "",
        "FocusData": {"events": [{"type": 0, "dt": 0}, {"type": 1, "dt": 5621}]},
        "HpChannelClick": 0, "HpCreatorTabClick": 0, "HpFilterClick": 0,
        "HpIconCloseClick": 0, "HpIconInputClick": 0, "HpIconSearchClick": 0,
        "KeyboardData": "",
        "MouseBaseX": 484, "MouseBaseY": 121,
        "MouseData": {"events": [
            {"dx": 1, "dy": 0, "dt": 0, "type": 235},
            {"dx": 0, "dy": 0, "dt": 0, "type": 1},
            {"dx": 1, "dy": -3, "dt": 68, "type": 239},
            {"dx": -7, "dy": -3, "dt": 21, "type": 1},
            {"dx": -262, "dy": -30, "dt": 808, "type": 156},
            {"dx": -174, "dy": -13, "dt": 752, "type": 2},
        ]},
        "PhantomjsV1": 0, "PhantomjsV2": 0,
        "PlayWrightV1": 0, "PlayWrightV2": 0, "PlayWrightV3": 0,
        "PuppteerV1": 0,
        "RequestHash": xxh32(uri, seed=0),
        "SeleniumV1": 0,
        "SignCostTime": {"signCost": random.randint(10, 40), "transformCost": -1},
        "TouchData": "", "UndetectedChromeDriverV1": 0,
        "Uuid": "joiamkprgeyi238i", "VisibilityData": "", "WheelData": "", "WheelIsTrusted": 0,
        "WindowBaseHeight": 1106,
        "WindowBaseWidth": 486,
        "WindowResizeData": "",
        "isCodeBeautify": 0, "isStealthV1": 0, "stealthJs": 0,
        "Timestamp": str(now_ms),
    }
    max_mouse_dt = max(e["dt"] for e in fp["MouseData"]["events"])
    max_focus_dt = max(e["dt"] for e in fp["FocusData"]["events"])
    fp.update({
        "MouseBaseTime": str(now_ms - max_mouse_dt - random.randint(50, 300)),
        "FocusBaseTime": str(now_ms - max_focus_dt - random.randint(100, 1000)),
        "WindowBaseTime": str(now_ms - random.randint(30_000, 20 * 60_000)),
    })
    return serialize_payload(fp, mtime=int(now_ms // 1000))


def json_dumps_compact(value: Any) -> str:
    import json
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def serialize_payload(values: Dict[str, Any], *, xorkey: Any = None, mtime: int = 0,
                      compresslevel: int = 6) -> bytes:
    """按 ORDER 编排记录 → 异或掩码 → fflate gzip，字节级对齐浏览器。"""
    key = _normalize_xorkey(xorkey, values["Timestamp"])
    values = dict(values)
    values["Xorkeyverifyvalue"] = xxh32(key)
    records = [_build_record(name, values[name]) for name in ORDER]
    payload = b"".join(records[:2] + [_xor_repeating(rec, key) for rec in records[2:]])
    return bytes(gzip_sync(payload, level=compresslevel, mtime=mtime))
