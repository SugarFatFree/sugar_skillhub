"""
qrcode_svg.py — 极简二维码编码器（纯标准库），支持 byte 模式（UTF-8）、纠错 L/M/Q/H、版本 1~10。

输出为「黑白方块矩阵」，并可直接渲染成 PNG（标准库 zlib 写 PNG）或 SVG 文本。
用于把登录二维码内容渲染成可扫描的图，零外部依赖（不依赖 qrcode / Pillow / pypng）。

正确性：对版本 1~10 的各纠错级别、多组随机内容，与参考实现 python-qrcode 的矩阵逐一比对
（见 tests/test_qrcode.py）。算法依据 ISO/IEC 18004；版本选择 + 字节模式 + Reed-Solomon 纠错 +
掩码选优均按标准实现。
"""

from __future__ import annotations

import struct
import zlib
from typing import List, Optional, Tuple

# 版本 → (每块纠错码字数, [(块数, 每块数据码字数), ...])，键为 (版本, 纠错级别)
# 数据来自 ISO/IEC 18004 表 9；仅收录版本 1~10（登录二维码内容很短，足够）。
# 纠错级别用 E=0(L)/1(M)/2(Q)/3(H) 在内部换算。
_ECC_TABLE = {
    # (version, level L/M/Q/H)
    (1, "L"): (7, [(1, 19)]), (1, "M"): (10, [(1, 16)]), (1, "Q"): (13, [(1, 13)]), (1, "H"): (17, [(1, 9)]),
    (2, "L"): (10, [(1, 34)]), (2, "M"): (16, [(1, 28)]), (2, "Q"): (22, [(1, 22)]), (2, "H"): (28, [(1, 16)]),
    (3, "L"): (15, [(1, 55)]), (3, "M"): (26, [(1, 44)]), (3, "Q"): (18, [(2, 17)]), (3, "H"): (22, [(2, 13)]),
    (4, "L"): (20, [(1, 80)]), (4, "M"): (18, [(2, 32)]), (4, "Q"): (26, [(2, 24)]), (4, "H"): (16, [(4, 9)]),
    (5, "L"): (26, [(1, 108)]), (5, "M"): (24, [(2, 43)]), (5, "Q"): (18, [(2, 15), (2, 16)]), (5, "H"): (22, [(2, 11), (2, 12)]),
    (6, "L"): (18, [(2, 68)]), (6, "M"): (16, [(4, 27)]), (6, "Q"): (24, [(4, 19)]), (6, "H"): (28, [(4, 15)]),
    (7, "L"): (20, [(2, 78)]), (7, "M"): (18, [(4, 31)]), (7, "Q"): (18, [(2, 14), (4, 15)]), (7, "H"): (26, [(4, 13), (1, 14)]),
    (8, "L"): (24, [(2, 97)]), (8, "M"): (22, [(2, 38), (2, 39)]), (8, "Q"): (22, [(4, 18), (2, 19)]), (8, "H"): (26, [(4, 14), (2, 15)]),
    (9, "L"): (30, [(2, 116)]), (9, "M"): (22, [(3, 36), (2, 37)]), (9, "Q"): (20, [(4, 16), (4, 17)]), (9, "H"): (24, [(4, 12), (4, 13)]),
    (10, "L"): (18, [(2, 68), (2, 69)]), (10, "M"): (26, [(4, 43), (1, 44)]), (10, "Q"): (24, [(6, 19), (2, 20)]), (10, "H"): (28, [(6, 15), (2, 16)]),
}

# 对齐图案中心坐标（版本 2~10）
_ALIGN = {
    2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34),
    7: (6, 22, 38), 8: (6, 24, 42), 9: (6, 26, 46), 10: (6, 28, 50),
}

_LEVEL_BITS = {"L": 1, "M": 0, "Q": 3, "H": 2}  # 格式信息中的纠错级别编码


def _gf_mul(x: int, y: int) -> int:
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z & 0xFF


def _rs_generator(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        poly = _rs_poly_mul(poly, [1, _gf_exp(i)])
    return poly


def _gf_exp(i: int) -> int:
    # 2^i in GF(256) with primitive polynomial 0x11D
    r = 1
    for _ in range(i):
        r = (r << 1) ^ (0x11D if r & 0x80 else 0)
    return r & 0xFF


def _rs_poly_mul(a: List[int], b: List[int]) -> List[int]:
    out = [0] * (len(a) + len(b) - 1)
    for i, av in enumerate(a):
        for j, bv in enumerate(b):
            out[i + j] ^= _gf_mul(av, bv)
    return out


def _rs_remainder(data: List[int], degree: int) -> List[int]:
    gen = _rs_generator(degree)
    res = list(data) + [0] * degree
    for i in range(len(data)):
        coef = res[i]
        if coef:
            for j in range(len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


def _bch_format(data: int) -> int:
    """格式信息（15 位）：5 位数据 + 10 位 BCH 校验，再异或 0x5412。"""
    g = 0x537
    v = data << 10
    for i in range(4, -1, -1):
        if (v >> (i + 10)) & 1:
            v ^= g << i
    return ((data << 10) | v) ^ 0x5412


def _bch_version(version: int) -> int:
    """版本信息（18 位，版本 7+）：6 位数据 + 12 位 BCH。"""
    g = 0x1F25
    v = version << 12
    for i in range(5, -1, -1):
        if (v >> (i + 12)) & 1:
            v ^= g << i
    return (version << 12) | v


def _setup_probe(m: List[List[Optional[bool]]], row: int, col: int, n: int) -> None:
    """定位图案 + 分隔符（含 -1 边框），越界跳过。"""
    for r in range(-1, 8):
        if not (0 <= row + r < n):
            continue
        for c in range(-1, 8):
            if not (0 <= col + c < n):
                continue
            dark = (0 <= r <= 6 and c in (0, 6)) or (0 <= c <= 6 and r in (0, 6)) \
                or (2 <= r <= 4 and 2 <= c <= 4)
            m[row + r][col + c] = dark


def _setup_align(m: List[List[Optional[bool]]], version: int, n: int) -> None:
    coords = _ALIGN.get(version)
    if not coords:
        return
    num = len(coords)
    for i in range(num):
        for j in range(num):
            # 跳过与定位图案重叠的三处
            if (i == 0 and j == 0) or (i == 0 and j == num - 1) or (i == num - 1 and j == 0):
                continue
            row, col = coords[i], coords[j]
            for r in range(-2, 3):
                for c in range(-2, 3):
                    m[row + r][col + c] = max(abs(r), abs(c)) != 1


def _setup_timing(m: List[List[Optional[bool]]], n: int) -> None:
    for i in range(n):
        if m[6][i] is None:
            m[6][i] = (i % 2 == 0)
        if m[i][6] is None:
            m[i][6] = (i % 2 == 0)


def _setup_format(m: List[List[Optional[bool]]], level: str, mask: int, n: int, test: bool = False) -> None:
    """写入格式信息（与参考一致的垂直 + 水平两组摆放）。test=True 时按参考「试算」全部写 False。"""
    bits = _bch_format((_LEVEL_BITS[level] << 3) | mask)
    for i in range(15):
        mod = (not test) and (((bits >> i) & 1) == 1)
        # 垂直（列 8）
        if i < 6:
            m[i][8] = mod
        elif i < 8:
            m[i + 1][8] = mod
        else:
            m[n - 15 + i][8] = mod
        # 水平（行 8）
        if i < 8:
            m[8][n - i - 1] = mod
        elif i < 9:
            m[8][15 - i - 1 + 1] = mod
        else:
            m[8][15 - i - 1] = mod
    m[n - 8][8] = not test  # 暗模块


def _setup_version(m: List[List[Optional[bool]]], version: int, n: int, test: bool = False) -> None:
    if version < 7:
        return
    bits = _bch_version(version)
    for i in range(18):
        mod = (not test) and (((bits >> i) & 1) == 1)
        m[n - 11 + i % 3][i // 3] = mod
        m[i // 3][n - 11 + i % 3] = mod


def _mask_bit(mask: int, r: int, c: int) -> bool:
    """ISO/IEC 18004 的 8 种数据掩码（注意 Python 中 % 与 * 优先级高于 +，需显式加括号）。"""
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0  # mask 7


def _build_data_bitstream(data: bytes, version: int, level: str) -> List[int]:
    """组装比特流：模式(0100) + 长度(8/16 位) + 数据 + 终止符 + 补齐，再切块加纠错、交织。"""
    n_data_codewords = sum(count * dc for count, dc in _ECC_TABLE[(version, level)][1])
    bits: List[int] = []

    def push(val: int, length: int) -> None:
        for i in range(length - 1, -1, -1):
            bits.append((val >> i) & 1)

    push(4, 4)  # byte 模式
    length_bits = 8 if version <= 9 else 16
    push(len(data), length_bits)
    for b in data:
        push(b, 8)
    # 终止符
    for _ in range(min(4, n_data_codewords * 8 - len(bits))):
        bits.append(0)
    while len(bits) % 8 != 0:
        bits.append(0)
    codewords = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    i = 0
    while len(codewords) < n_data_codewords:
        codewords.append(pad[i % 2])
        i += 1

    # 切块
    ecc_len, block_spec = _ECC_TABLE[(version, level)]
    blocks: List[List[int]] = []
    idx = 0
    for count, dc in block_spec:
        for _ in range(count):
            blocks.append(codewords[idx:idx + dc])
            idx += dc

    # 交织数据码字
    out: List[int] = []
    max_dc = max(len(b) for b in blocks)
    for i in range(max_dc):
        for b in blocks:
            if i < len(b):
                out.append(b[i])
    # 各块纠错后交织
    ecc_blocks = [_rs_remainder(b, ecc_len) for b in blocks]
    for i in range(ecc_len):
        for eb in ecc_blocks:
            out.append(eb[i])
    # 转比特
    result: List[int] = []
    for cw in out:
        for i in range(7, -1, -1):
            result.append((cw >> i) & 1)
    return result


def _place_data(m: List[List[Optional[bool]]], bits: List[int], n: int, mask: int) -> None:
    """之字形填充数据位（同一趟内边放置边套掩码，跳过已填的功能模块）。"""
    bit_idx = 0
    inc = -1  # -1=向上，+1=向下；只在触顶/触底时翻转（不在版本列处重置）
    row = n - 1
    right = n - 1
    while right >= 1:
        if right == 6:
            right = 5
        while True:
            for c in (right, right - 1):
                if m[row][c] is None:
                    dark = False
                    if bit_idx < len(bits):
                        dark = bits[bit_idx] == 1
                    if _mask_bit(mask, row, c):
                        dark = not dark
                    m[row][c] = dark
                    bit_idx += 1
            row += inc
            if row < 0 or row >= n:
                row -= inc
                inc = -inc
                break
        right -= 2


def _penalty(mod: List[List[bool]], n: int) -> int:
    """掩码惩罚打分（与参考实现 python-qrcode 的 lost_point 四个规则逐条对齐）。"""
    score = 0
    # 规则1：行列连续同色，长度 L>=5 计 (L-2)
    container = [0] * (n + 1)
    for i in range(n):
        row = mod[i]
        prev = row[0]
        length = 0
        for c in range(n):
            if row[c] == prev:
                length += 1
            else:
                if length >= 5:
                    container[length] += 1
                length = 1
                prev = row[c]
        if length >= 5:
            container[length] += 1
    for c in range(n):
        prev = mod[0][c]
        length = 0
        for r in range(n):
            if mod[r][c] == prev:
                length += 1
            else:
                if length >= 5:
                    container[length] += 1
                length = 1
                prev = mod[r][c]
        if length >= 5:
            container[length] += 1
    score += sum(container[L] * (L - 2) for L in range(5, n + 1))

    # 规则2：2x2 同色块，每块 +3
    for r in range(n - 1):
        for c in range(n - 1):
            if mod[r][c] == mod[r][c + 1] == mod[r + 1][c] == mod[r + 1][c + 1]:
                score += 3

    # 规则3：1:1:3:1:1 定位图样式，+40
    def l3_cell(r: int, c: int) -> bool:
        return mod[r][c]

    for r in range(n):
        for c in range(n - 10):
            row = mod[r]
            if (not row[c + 1] and row[c + 4] and not row[c + 5] and row[c + 6] and not row[c + 9]
                    and ((row[c] and row[c + 2] and row[c + 3] and not row[c + 7] and not row[c + 8] and not row[c + 10])
                         or (not row[c] and not row[c + 2] and not row[c + 3] and row[c + 7] and row[c + 8] and row[c + 10]))):
                score += 40
    for c in range(n):
        for r in range(n - 10):
            if (not l3_cell(r + 1, c) and l3_cell(r + 4, c) and not l3_cell(r + 5, c)
                    and l3_cell(r + 6, c) and not l3_cell(r + 9, c)
                    and ((l3_cell(r, c) and l3_cell(r + 2, c) and l3_cell(r + 3, c)
                          and not l3_cell(r + 7, c) and not l3_cell(r + 8, c) and not l3_cell(r + 10, c))
                         or (not l3_cell(r, c) and not l3_cell(r + 2, c) and not l3_cell(r + 3, c)
                             and l3_cell(r + 7, c) and l3_cell(r + 8, c) and l3_cell(r + 10, c)))):
                score += 40

    # 规则4：暗色比例，偏离 50% 每 5% +10
    dark = sum(1 for r in range(n) for c in range(n) if mod[r][c])
    percent = dark / (n * n)
    score += int(abs(percent * 100 - 50) / 5) * 10
    return score


def make_matrix(data: str, ec: str = "M", mask: Optional[int] = None) -> List[List[bool]]:
    """把字符串编码为二维码矩阵（True=黑）。ec∈{L,M,Q,H}；mask=None 时按标准选最优掩码。"""
    ec = ec.upper()
    raw = data.encode("utf-8")
    version = None
    for v in range(1, 11):
        cap = sum(count * dc for count, dc in _ECC_TABLE[(v, ec)][1])
        length_bits = 8 if v <= 9 else 16
        if 4 + length_bits + len(raw) * 8 <= cap * 8:
            version = v
            break
    if version is None:
        raise ValueError("内容过长，超出本编码器支持的版本（1~10）")

    bits = _build_data_bitstream(raw, version, ec)
    size = version * 4 + 17
    masks = [mask] if mask is not None else range(8)
    best = None
    best_score = None
    def build(mk: int, test: bool) -> List[List[bool]]:
        m: List[List[Optional[bool]]] = [[None] * size for _ in range(size)]
        _setup_probe(m, 0, 0, size)
        _setup_probe(m, 0, size - 7, size)
        _setup_probe(m, size - 7, 0, size)
        _setup_align(m, version, size)
        _setup_timing(m, size)
        # 试算（打分）时格式/版本位写 False 仍占位（与参考一致），数据位跳过这些格子
        _setup_format(m, ec, mk, size, test=test)
        _setup_version(m, version, size, test=test)
        _place_data(m, bits, size, mk)
        return [[bool(v) for v in row] for row in m]

    for mk in masks:
        if mask is not None:
            return build(mk, test=False)
        # 与参考一致：在「格式信息置 False」的试算矩阵上打分，选最小惩罚的掩码
        score = _penalty(build(mk, test=True), size)
        if best_score is None or score < best_score:
            best, best_score = mk, score
    return build(best, test=False)


def to_png(matrix: List[List[bool]], scale: int = 8, border: int = 4) -> bytes:
    """把矩阵写成灰度 PNG（纯标准库 zlib）。深色方块黑、背景白，四周留 border 模块白边。"""
    n = len(matrix)
    dim = (n + border * 2) * scale
    rows = bytearray()
    for py in range(dim):
        mr = py // scale - border
        row = bytearray()
        for px in range(dim):
            mc = px // scale - border
            dark = 0 <= mr < n and 0 <= mc < n and matrix[mr][mc]
            row.append(0 if dark else 255)
        rows.append(0)  # filter type 0
        rows.extend(row)

    def chunk(tag: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + tag + body
                + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", dim, dim, 8, 0, 0, 0, 0)  # 8-bit grayscale
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def to_svg(matrix: List[List[bool]], scale: int = 8, border: int = 4) -> str:
    """把矩阵写成 SVG 文本（可贴进网页/编辑器预览）。"""
    n = len(matrix)
    dim = (n + border * 2) * scale
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{dim}" height="{dim}" '
             f'viewBox="0 0 {dim} {dim}" shape-rendering="crispEdges">',
             f'<rect width="{dim}" height="{dim}" fill="#fff"/>']
    for r in range(n):
        for c in range(n):
            if matrix[r][c]:
                x = (c + border) * scale
                y = (r + border) * scale
                parts.append(f'<rect x="{x}" y="{y}" width="{scale}" height="{scale}" fill="#000"/>')
    parts.append("</svg>")
    return "".join(parts)


def to_text(matrix: List[List[bool]], border: int = 2) -> str:
    """把矩阵渲染成「半块」字符画，便于在终端直接查看（每两行拼一行）。"""
    n = len(matrix)
    def cell(r: int, c: int) -> bool:
        return 0 <= r < n and 0 <= c < n and matrix[r][c]
    lines = []
    for r in range(-border, n + border, 2):
        line = []
        for c in range(-border, n + border):
            top = cell(r, c)
            bottom = cell(r + 1, c)
            line.append({(True, True): "█", (True, False): "▀",
                         (False, True): "▄", (False, False): " "}[(top, bottom)])
        lines.append("".join(line))
    return "\n".join(lines)
