# 开源参考与许可

本 skill 的请求签名算法（x-s / x-s-common / x-rap-param / 指纹序列化 / fflate 压缩 /
固定分组密码）为**独立 Python 实现**，参考了下列 MIT 许可项目的公开实现与思路：

- **Cialle/RedCrack** — 小红书 Web 端全站加密参数 Python 逆向（MIT）。
  `lib/crypto.py`、`lib/fingerprint.py`、`lib/fflate_py.py`、`lib/fixed_block_cipher.py`
  的核心算法移植/改写自该项目；`lib/fixed_cipher_tables.json` 为其固定表常量。
- **Cloxl/xhshow**、**cv-cat/Spider_XHS** 等同领域公开项目 — 供交叉核对端点与字段。

这些常量（字母表、XOR key、固定表、RC4 key）均来自浏览器公开前端包，**不是账号凭据**。
若相关权利人认为存在不当使用，请联系维护者处理。
