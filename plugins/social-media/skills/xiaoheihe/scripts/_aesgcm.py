"""
_aesgcm.py — 纯 Python AES-256-GCM 加密（仅用于小黑盒写请求 `_rnd` 签名）。

只用标准库（hashlib 提供 HMAC），零三方依赖。实现 AES-256（FIPS-197）分组加密 +
GCM 认证模式（NIST SP 800-38D），足以复现浏览器端 `_rnd` 的算法。
性能不追求极致（写请求量很小），正确性由 tests/test_parsers.py 的 `AesGcmTest` 标准向量回归保证。
"""

from __future__ import annotations

import hashlib
import hmac
import struct
from typing import List, Tuple

# ── AES S 盒与轮常量 ────────────────────────────────────────────────────────
_SBOX = [
    0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
    0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
    0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
    0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
    0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
    0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
    0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
    0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
    0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
    0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
    0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
    0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
    0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
    0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
    0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
    0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,
]


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else (a << 1) & 0xFF


def _mul(a: int, b: int) -> int:
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        a = _xtime(a)
        b >>= 1
    return p


def _expand_key(key: bytes) -> List[List[int]]:
    """AES-256 密钥扩展：返回 15 个 16 字节轮密钥（Nr=14）。"""
    nk = len(key) // 4  # 8 for AES-256
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        temp = list(w[i - 1])
        if i % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= rcon
            rcon = _xtime(rcon)
        elif nk > 6 and i % nk == 4:
            temp = [_SBOX[b] for b in temp]
        w.append([w[i - nk][j] ^ temp[j] for j in range(4)])
    return [sum(w[4 * r:4 * r + 4], []) for r in range(nr + 1)]


def _encrypt_block(block: bytes, round_keys: List[List[int]]) -> bytes:
    nr = len(round_keys) - 1
    state = [block[i] ^ round_keys[0][i] for i in range(16)]

    def add_round_key(rk: List[int]) -> None:
        for i in range(16):
            state[i] ^= rk[i]

    def sub_bytes() -> None:
        for i in range(16):
            state[i] = _SBOX[state[i]]

    def shift_rows() -> None:
        # state 为列主序：索引 = 4*col + row
        for r in range(1, 4):
            row = [state[4 * c + r] for c in range(4)]
            row = row[r:] + row[:r]
            for c in range(4):
                state[4 * c + r] = row[c]

    def mix_columns() -> None:
        for c in range(4):
            i = 4 * c
            a = state[i:i + 4]
            state[i + 0] = _mul(a[0], 2) ^ _mul(a[1], 3) ^ a[2] ^ a[3]
            state[i + 1] = a[0] ^ _mul(a[1], 2) ^ _mul(a[2], 3) ^ a[3]
            state[i + 2] = a[0] ^ a[1] ^ _mul(a[2], 2) ^ _mul(a[3], 3)
            state[i + 3] = _mul(a[0], 3) ^ a[1] ^ a[2] ^ _mul(a[3], 2)

    for rnd in range(1, nr):
        sub_bytes()
        shift_rows()
        mix_columns()
        add_round_key(round_keys[rnd])
    sub_bytes()
    shift_rows()
    add_round_key(round_keys[nr])
    return bytes(state)


# ── GCM ─────────────────────────────────────────────────────────────────────


def _gf128_mul(x: int, y: int) -> int:
    z = 0
    v = y
    for i in range(127, -1, -1):
        if (x >> i) & 1:
            z ^= v
        if v & 1:
            v = (v >> 1) ^ 0xE1000000000000000000000000000000
        else:
            v >>= 1
    return z


def _ghash(h: int, data: bytes) -> int:
    y = 0
    for i in range(0, len(data), 16):
        block = data[i:i + 16].ljust(16, b"\x00")
        y = _gf128_mul(y ^ int.from_bytes(block, "big"), h)
    return y


def _gctr(key_blocks: List[List[int]], icb: int, data: bytes) -> bytes:
    if not data:
        return b""
    out = bytearray()
    counter = icb
    for i in range(0, len(data), 16):
        block = _encrypt_block(counter.to_bytes(16, "big"), key_blocks)
        chunk = data[i:i + 16]
        out.extend(block[j] ^ chunk[j] for j in range(len(chunk)))
        # inc32：只自增低 32 位
        counter = (counter & ~0xFFFFFFFF) | ((counter + 1) & 0xFFFFFFFF)
    return bytes(out)


def encrypt(key: bytes, iv: bytes, plaintext: bytes, aad: bytes = b"") -> Tuple[bytes, bytes]:
    """AES-GCM 加密，返回 (密文, 16 字节认证标签)。"""
    if len(key) not in (16, 24, 32):
        raise ValueError("key 必须为 16/24/32 字节")
    round_keys = _expand_key(key)
    h = int.from_bytes(_encrypt_block(b"\x00" * 16, round_keys), "big")

    if len(iv) == 12:
        j0 = int.from_bytes(iv + b"\x00\x00\x00\x01", "big")
    else:
        s = (len(iv) * 8).to_bytes(8, "big")
        j0 = _ghash(h, iv + b"\x00" * ((16 - len(iv) % 16) % 16) + s)
    icb = (j0 & ~0xFFFFFFFF) | (((j0 & 0xFFFFFFFF) + 1) & 0xFFFFFFFF)

    ciphertext = _gctr(round_keys, icb, plaintext)

    def pad16(b: bytes) -> bytes:
        return b"\x00" * ((16 - len(b) % 16) % 16)

    auth = aad + pad16(aad) + ciphertext + pad16(ciphertext)
    auth += (len(aad) * 8).to_bytes(8, "big") + (len(ciphertext) * 8).to_bytes(8, "big")
    s_val = _ghash(h, auth)
    ek = int.from_bytes(_encrypt_block(j0.to_bytes(16, "big"), round_keys), "big")
    return ciphertext, (s_val ^ ek).to_bytes(16, "big")
