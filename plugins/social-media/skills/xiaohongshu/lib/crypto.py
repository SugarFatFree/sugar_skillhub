"""
crypto.py — 小红书 Web 端请求签名（x-s / x-s-common / x-rap-param / x-b3 / x-xray）。

算法实现移植自 MIT 许可的 Cialle/RedCrack（见 references/credits.md），为纯 Python 标准库实现：
  · 自定义字母表 Base64
  · x-s：MD5 + 自定义哈希 + XOR + 自研编码，前缀 "XYS_"
  · x-s-common：RC4 + CRC32 风格 mrc + 魔改 Base64
  · x-rap-param：定长二进制指纹记录 + 固定分组密码 + fflate gzip + 自定义帧头
所有函数都是纯函数或只依赖标准库的随机/时间，便于单测与复现。
"""

from __future__ import annotations

import base64
import hashlib
import json
import random
import struct
import time
import urllib.parse
from typing import Any, Dict, List, Optional

from . import fingerprint as fpmod
from .fixed_block_cipher import encrypt_bytes_with_length, xor_repeating

# ── 固定常量（来自 web 包，非账号凭据）──────────────────────────────────────
APP_ID = "xhs-pc-web"
LANGUAGE_VERSION = "4.3.5"
ARTIFACT_VERSION = "6.12.3"
OS_SYSTEM = "Windows"
PLAT_CODE = 5
BASE64_TABLE = "ZmserbBoHQtNP+wOcza/LpngG8yJq42KWYj0DSfdikx3VT16IlUAFM97hECvuRX5"
X3_BASE64_TABLE = "MfgqrsbcyzPQRStuvC7mn501HIJBo2DEFTKdeNOwxWXYZap89+/A4UVLhijkl63G"
X3_PREFIX = "mns0301_"
XOR_KEY = [
    113, 163, 2, 37, 119, 147, 39, 29, 221, 39, 59, 206, 227, 228, 185, 141, 157, 121, 53, 225,
    218, 51, 245, 118, 94, 46, 168, 175, 182, 220, 119, 165, 26, 73, 157, 35, 182, 124, 32, 102,
    0, 37, 134, 12, 191, 19, 212, 84, 13, 146, 73, 127, 88, 104, 108, 87, 78, 80, 143, 70, 225,
    149, 99, 68, 243, 145, 57, 191, 79, 175, 34, 163, 238, 241, 32, 183, 146, 88, 20, 91, 47,
    235, 81, 147, 182, 71, 134, 105, 150, 18, 152, 231, 155, 237, 202, 100, 110, 26, 105, 58,
    146, 97, 84, 165, 167, 161, 189, 28, 240, 222, 219, 116, 47, 145, 122, 116, 122, 30, 56,
    139, 35, 79, 34, 119, 81, 109, 183, 17, 96, 53, 67, 151, 48, 250, 97, 233, 130, 42, 14, 202,
    123, 255, 114, 216,
]
B1_RC4_KEY = b"xhswebmplfbt"

# 需要 x-rap-param 的接口（浏览器 window.anti_hp_sign_config）
XRAP_URLS = {
    "https://edith.xiaohongshu.com/api/sns/web/v1/homefeed",
    "https://edith.xiaohongshu.com/api/sns/web/v1/search/notes",
    "https://edith.xiaohongshu.com/api/sns/web/v1/user_posted",
    "https://edith.xiaohongshu.com/api/sns/web/v1/feed",
    "https://edith.xiaohongshu.com/api/sns/web/v1/comment/post",
}


# ── 自定义 Base64 ────────────────────────────────────────────────────────────


def _triplet_to_base64(value: int, alphabet: str) -> str:
    return (alphabet[(value >> 18) & 63] + alphabet[(value >> 12) & 63]
            + alphabet[(value >> 6) & 63] + alphabet[value & 63])


def b64_encode(data: bytes, alphabet: str) -> str:
    """按自定义字母表的 Base64 编码（与 RedCrack b64_encode 等价）。"""
    r = len(data)
    d = r % 3
    out: List[str] = []
    s = 16383
    u = 0
    limit = r - d
    while u < limit:
        end = min(u + s, limit)
        for f in range(u, end, 3):
            c_val = ((data[f] << 16) & 0xFF0000) + ((data[f + 1] << 8) & 0xFF00) + (data[f + 2] & 0xFF)
            out.append(_triplet_to_base64(c_val, alphabet))
        u += s
    if d == 1:
        e = data[r - 1]
        out.append(alphabet[e >> 2] + alphabet[(e << 4) & 63] + "==")
    elif d == 2:
        e = (data[r - 2] << 8) + data[r - 1]
        out.append(alphabet[e >> 10] + alphabet[(e >> 4) & 63] + alphabet[(e << 2) & 63] + "=")
    return "".join(out)


def encode_utf8_from_percent(text: str) -> List[int]:
    """把（可能含 %XX 的）字符串转成字节列表，用于自定义 Base64 输入。"""
    result: List[int] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "%" and i + 2 < len(text):
            try:
                result.append(int(text[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        result.append(ord(c))
        i += 1
    return result


# ── x-s ─────────────────────────────────────────────────────────────────────


def _u32_add(a: int, b: int) -> int:
    return (a + b) & 0xFFFFFFFF


def _js_rotl(n: int, d: int) -> int:
    return ((n << d) | (n >> (32 - d))) & 0xFFFFFFFF


def _diy_hasher(data: List[int]) -> bytes:
    length = len(data)
    s1 = 1831565813 ^ length
    s2 = 461845907 ^ (length << 8)
    s3 = 2246822507 ^ (length << 16)
    s4 = 3266489909 ^ (length << 24)
    for i in range(0, len(data), 8):
        chunk = data[i:i + 8] + [0] * (8 - len(data[i:i + 8]))
        v0 = int.from_bytes(bytes(chunk[:4]), "little")
        v1 = int.from_bytes(bytes(chunk[4:8]), "little")
        s1 = _js_rotl(_u32_add(s1, v0) ^ s3, 7)
        s2 = _js_rotl(_u32_add(s2 ^ v0, s4), 11)
        s3 = _js_rotl(_u32_add(s3, v1) ^ s1, 13)
        s4 = _js_rotl(_u32_add(s4 ^ v1, s2), 17)
    t1 = s1 ^ length
    t2 = t1 ^ s2
    t3 = _u32_add(t2, s3)
    t4 = t3 ^ s4
    r1, r2, r3, r4 = _js_rotl(t1, 9), _js_rotl(t2, 13), _js_rotl(t3, 17), _js_rotl(t4, 19)
    p1 = _u32_add(r1, r3)
    p2 = r2 ^ r4
    p3 = _u32_add(r3, p1)
    p4 = r4 ^ p2
    return (p1.to_bytes(4, "little") + p2.to_bytes(4, "little")
            + p3.to_bytes(4, "little") + p4.to_bytes(4, "little"))


def _x3(cookie_a1: str, loadts: int, uri: str, params: Optional[Dict[str, Any]],
        data: Optional[Dict[str, Any]]) -> str:
    if params:
        query = urllib.parse.urlencode(params).replace("%2C", ",")
        uri = f"{uri}?{query}"
    md5_url_params = hashlib.md5(uri.encode()).hexdigest()
    if data is not None:
        uri = uri + json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    md5_url_params_data = hashlib.md5(uri.encode()).hexdigest()

    random_num = int(random.random() * 4294967295)
    timestamp = int(time.time() * 1000)
    num = int(random.random() * 99) + 1

    parts: List[int] = [121, 104, 96, 41]
    parts += list(random_num.to_bytes(4, "little"))
    parts += list(timestamp.to_bytes(8, "little"))
    parts += list(loadts.to_bytes(8, "little"))
    parts += list(num.to_bytes(4, "little"))
    parts += list((1352).to_bytes(4, "little"))
    parts += list(len(uri.encode("utf-8")).to_bytes(4, "little"))
    parts += [b ^ (random_num & 255) for b in list(bytes.fromhex(md5_url_params_data))][0:8]
    a1_bytes = list(cookie_a1.encode("utf-8"))
    parts += [len(a1_bytes)] + a1_bytes
    app_bytes = list(APP_ID.encode("utf-8"))
    parts += [len(app_bytes)] + app_bytes
    parts += [1, (random_num & 255) ^ 115, 249, 65, 103, 103, 201, 181, 131, 99, 94, 7, 68, 250, 132, 21]
    parts += [2, 97, 51, 16]
    ts_and_md5 = list(_diy_hasher(list(timestamp.to_bytes(8, "little")) + list(bytes.fromhex(md5_url_params))))
    parts += [i ^ (random_num & 255) for i in ts_and_md5]

    encrypted = [i ^ j for i, j in zip(parts, XOR_KEY)]
    return X3_PREFIX + b64_encode(bytes(encrypted), X3_BASE64_TABLE)


def encrypt_xs(cookie_a1: str, loadts: int, uri: str, params: Optional[Dict[str, Any]] = None,
               data: Optional[Dict[str, Any]] = None) -> str:
    payload = {
        "x0": LANGUAGE_VERSION,
        "x1": APP_ID,
        "x2": OS_SYSTEM,
        "x3": _x3(cookie_a1, loadts, uri, params, data),
        "x4": "" if data is None else "object",
    }
    encoded = b64_encode(
        encode_utf8_from_percent(
            urllib.parse.quote(json.dumps(payload, separators=(",", ":")), safe="-_.!~*'()")
        ),
        BASE64_TABLE,
    )
    return "XYS_" + encoded


# ── RC4 / x-s-common ────────────────────────────────────────────────────────


def rc4(key: bytes, data: bytes) -> bytes:
    """纯 Python RC4。"""
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray()
    i = j = 0
    for byte in data:
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out.append(byte ^ s[(s[i] + s[j]) & 0xFF])
    return bytes(out)


def _jsint(num: int) -> int:
    return num % (2 ** 32) if num >= 2 ** 31 else num - 2 ** 32


def _diy_mrc(text: str) -> int:
    mrc_list = []
    for i in range(255, -1, -1):
        j = i
        for _ in range(8, 0, -1):
            j = ((j >> 1) ^ 0xEDB88320) & 0xFFFFFFFF if j & 1 else (j >> 1) & 0xFFFFFFFF
        mrc_list.insert(0, j & 0xFFFFFFFF)
    i = -1
    for ch in text:
        i = (mrc_list[255 & i ^ ord(ch)] ^ ((i & 0xFFFFFFFF) >> 8)) & 0xFFFFFFFF
    return -1 ^ _jsint(i) ^ 0xEDB88320


def _encrypt_b1(fp: Dict[str, Any]) -> str:
    keys = ["x33", "x34", "x35", "x36", "x37", "x38", "x39", "x42", "x43", "x44",
            "x45", "x46", "x48", "x49", "x50", "x51", "x52", "x82"]
    b1_fp = {k: fp[k] for k in keys}
    text = json.dumps(b1_fp, separators=(",", ":"), ensure_ascii=False)
    ciphertext = rc4(B1_RC4_KEY, text.encode("utf-8")).decode("latin1")
    encoded_url = urllib.parse.quote(ciphertext, safe="!*'()~_-")
    b: List[int] = []
    for part in encoded_url.split("%")[1:]:
        chars = list(part)
        b.append(int("".join(chars[:2]), 16))
        b.extend(ord(j) for j in chars[2:])
    return b64_encode(bytes(b), BASE64_TABLE)


def encrypt_xsc(cookie_a1: str, fp: Dict[str, Any]) -> str:
    b1 = _encrypt_b1(fp)
    source = {
        "s0": PLAT_CODE, "s1": "", "x0": "1",
        "x1": LANGUAGE_VERSION, "x2": OS_SYSTEM, "x3": APP_ID, "x4": ARTIFACT_VERSION,
        "x5": cookie_a1, "x6": "", "x7": "", "x8": b1,
        "x9": _diy_mrc("" + "" + b1), "x10": fp["x39"], "x11": "normal",
    }
    encoded = b64_encode(
        encode_utf8_from_percent(
            urllib.parse.quote(json.dumps(source, separators=(",", ":"), ensure_ascii=False),
                               safe="-_.!~*'()")
        ),
        BASE64_TABLE,
    )
    return encoded


# ── x-b3 / x-xray ───────────────────────────────────────────────────────────


def random_hex(length: int = 16, chars: str = "abcdef0123456789") -> str:
    return "".join(random.choices(chars, k=length))


def encrypt_xb3() -> str:
    return random_hex(16, "abcdef0123456789")


class XrayState:
    """x-xray-traceid 的序列号发生器（每次调用自增）。"""

    def __init__(self) -> None:
        self._seq = random.randint(0, (1 << 23) - 1)

    def next(self) -> int:
        self._seq += 1
        return self._seq

    def header(self) -> str:
        seq = self.next()
        part1 = hex((int(time.time() * 1000) << 23) | seq)[2:].zfill(16)
        high32 = int(random.random() * (1 << 32))
        low32 = int(random.random() * (1 << 32))
        part2 = hex((high32 << 32) | low32)[2:].zfill(16)
        return part1 + part2


# ── x-rap-param ─────────────────────────────────────────────────────────────


def _rand_str(length: int) -> str:
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(random.choice(alphabet) for _ in range(length))


def _build_header(meta: Dict[str, int]) -> bytes:
    return struct.pack(
        ">BBBBIIIIIIII",
        (meta["protocolVersion"] << 2) + 3, meta["headerLen"], meta["protocolCryptType"],
        meta["randomStrLength"], meta["protocolCryptVersion"], meta["keyLength"],
        meta["payloadLen"], meta["bodyhash"], meta["sdkVersion"], meta["bodyEncryTime"],
        meta["flags"], meta["trailerLen"],
    )


def encrypt_xrap_param(url: str, data: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """对命中 XRAP_URLS 的接口生成 x-rap-param；其他接口返回 None。"""
    if url not in XRAP_URLS:
        return None
    finish_ts = int(time.time() * 1000)
    raw_payload = fpmod.build_fp_payload(url, data, finish_ts)
    aes_key = _rand_str(16).encode("latin1")
    encrypted_key = encrypt_bytes_with_length(aes_key)
    encrypted_payload = encrypt_bytes_with_length(xor_repeating(raw_payload, aes_key))
    random_string = _rand_str(random.randint(4, 6))
    payload_body = list(random_string.encode("latin1")) + list(encrypted_key) + list(encrypted_payload)
    meta = {
        "protocolVersion": 1, "headerLen": 36, "protocolCryptType": 1,
        "randomStrLength": len(random_string), "protocolCryptVersion": 1,
        "keyLength": len(encrypted_key), "payloadLen": len(encrypted_payload),
        "bodyhash": fpmod.xxh32(bytes(payload_body), seed=0), "sdkVersion": 10300,
        "bodyEncryTime": random.randint(100, 500), "flags": 0, "trailerLen": 0,
    }
    return base64.b64encode(_build_header(meta) + bytes(payload_body)).decode()


# ── 会话级签名头 ────────────────────────────────────────────────────────────


class Signer:
    """把上述签名器组合成「每次请求前的头生成器」。"""

    def __init__(self, a1: str, loadts: int, fp: Dict[str, Any]) -> None:
        self.a1 = a1
        self.loadts = int(loadts)
        self.fp = fp
        self.xray = XrayState()

    def headers(self, method: str, url: str, params: Optional[Dict[str, Any]] = None,
                data: Optional[Dict[str, Any]] = None, cookies: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        """只生成随请求变化的安全头（x-b3 / x-xray / x-s / x-s-common / x-rap-param / x-t）。"""
        if cookies is not None:
            fpmod.update_fingerprint(self.fp, cookies, url)
        uri = urllib.parse.urlsplit(url).path if url.startswith("http") else url
        out = {
            "x-b3-traceid": encrypt_xb3(),
            "x-xray-traceid": self.xray.header(),
            "x-s": encrypt_xs(self.a1, self.loadts, uri, params, data),
            "x-s-common": encrypt_xsc(self.a1, self.fp),
            "x-t": str(int(time.time() * 1000)),
        }
        rap = encrypt_xrap_param(url, data)
        if rap:
            out["x-rap-param"] = rap
        return out


def gen_a1_webid() -> tuple:
    """本地生成游客 a1 / webId（服务端仍可能要求登录，仅作无 Cookie 时的兜底）。"""
    hex_ts = hex(int(time.time() * 1000))[2:]
    rand = "".join(random.choices("abcdefghijklmnopqrstuvwxyz1234567890", k=30))
    text = hex_ts + rand + str(PLAT_CODE) + "0" + "000"
    import zlib
    crc = zlib.crc32(text.encode()) & 0xFFFFFFFF
    a1 = (text + str(crc))[:52]
    return a1, hashlib.md5(a1.encode()).hexdigest()
