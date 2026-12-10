# 小黑盒接口契约与签名说明

> 小黑盒接口属**非公开、可能变化**的客户端契约，不是平台承诺稳定的自动化 API。
> 本文件记录实现所依据的端点与算法，便于上游变更时定位修复点。
> 实现分布在 `scripts/`：`heybox_client.py`（读接口 / hkey / 写签名）、`login.py`（扫码登录）、
> `tasks.py`（签到/领券/抢券/抽奖/关注/删帖）、`notify.py`（通知单次拉取）、`_aesgcm.py`（写请求 AES-256-GCM）；
> 本文件只做说明。

## 端点

| 用途 | 方法 | 路径 | 认证 | 备注 |
| :- | :- | :- | :- | :- |
| 帖子/楼层树 | GET | `/bbs/app/link/tree` | hkey 签名；强风控时需 Cookie | 图片在 `item_list`/`content` 的块结构里 |
| 游戏搜索 | GET | `/bbs/app/api/general/search/v1` | hkey 签名 | `search_type=game`，取 `type=game` 条目 |
| 全球区价 | GET | `/game/get_game_global_prices/` | 免签名，需 Referer | `result.prices[]`，金额已折算 RMB |
| 历史价格 | GET | `/game/get_game_prices/history/v2` | hkey 签名 | 未登录常返回空 `result`（合法的「无数据」） |
| 二维码 | GET | `/account/get_qrcode_url/` | 匿名 | 返回二维码内容 |
| 扫码状态 | GET | `/account/qr_state/` | 匿名 | 轮询扫码结果 |
| 登录态 | GET | `/bbs/app/api/user/permission` | hkey 签名 + Cookie | 校验 Cookie 是否有效 |

> hkey 以 `API_BASE + PATH_*` 的**完整路径**（规整成 `/a/b/`）计算：历史价即
> `/game/get_game_prices/history/v2/`，实际请求为 `https://api.xiaoheihe.cn/game/get_game_prices/history/v2`。
> 签名与请求用的必须是同一条 `PATH_*` 常量，签错路径会返回「验证参数错误」。

## Web 客户端固定参数

```text
os_type=web  app=web  client_type=web  version=999.0.4  web_version=2.5
x_client_type=web  x_app=heybox_website  x_os_type=Windows  device_info=Chrome  _notip=true
```

## hkey 签名算法

输入：`path`、`timestamp`（秒）、`nonce`（大写字串）。输出：**5 位前缀 + 2 位校验和**。

1. **路径规整**为 `/a/b/`（首尾各一斜杠，去掉空段）。
2. 字母表 `ALPHABET = "AB45STUVWZEFGJ6CH01D237IXYPQRKLMN89"`（30 字符）。
3. 三段分别逐字符映射 `ALPHABET[ord(c) % len]`：
   - 时间戳部分用 `ALPHABET[:-2]`（去掉末 2 位）；
   - 路径部分、nonce 部分用完整 `ALPHABET`。
4. 三段**交错拼接**（round-robin），截取前 20 字符，做 MD5。
5. 取 MD5 末 6 个字符，对 4 字节做一轮 **GF(2^8)** 线性混合（多项式 `0x1B`），
   求和 `% 100` 得 2 位校验和。
6. 前缀 = MD5 前 5 字符用 `ALPHABET[:-4]` 映射；拼上校验和即 hkey。

已用 JS 参考实现（yowiv08/heybox `signature.js`）的固定向量做字节级回归，见
`tests/test_heybox_client.py`。

## 响应结构要点

- 统一先看 `status`：`ok` 才成功；`show_captcha` 为人机验证；`relogin` / 含「请先登录」
  为需登录。实现见 `_status_guard()`。
- 帖子正文：`link.text`（完整）优先于 `link.description`（截断）；图片块
  `type in {img,image,photo}` → `url`；视频 `video_url`。
- 搜索：`result.items[].info`，`steam_appid`（主机条目也用此字段）、`platform_infos[].key`、
  `price{current,initial,discount}`、`score`。
- 区价：`result.prices[]{name,cc,current,initial,discount}`（RMB）。
- 历史价：`result` 结构随登录态变化；空对象 = 无数据。

## 匿名可用性（2026-12 直连实测）

- `price-regions`（全球区价）：匿名可用，返回各区人民币价 ✅
- `price-history`（历史价）：匿名可用，返回 `prices[]{date,discount,price,currency,rmb_price}` ✅
- `search`（游戏搜索）：匿名 `status=ok` 但 `items` 为空（上游要求登录态）⚠️
- `post`（帖子树）：匿名返回 `show_captcha`（机房 IP 风控）⚠️

## 扫码登录

- `GET /account/get_qrcode_url/` 返回 `result.qr_url`（形如 `.../account/qr_login/?qr=<uuid>&app=web`），匿名可用。
- `GET /account/qr_state/?qr=<uuid>&app=web` 轮询：`result.error` = `wait`（待扫）/ `scanned` / `ok`（成功）。
- 实现见 `scripts/login.py`（`start_qr` / `poll_state` / `extract_credentials` / `save_cookies` / `render_qr`）；
  二维码用 `lib/qrcode_svg.py` 纯标准库渲染成 PNG / SVG / 终端字符画。
- 手机号验证码登录：未验证到公开接口，本 skill 不含。

## 写请求 `_rnd`（v16）

评论 / 发帖等写请求在查询参数上额外带 `_rnd`：

```text
_rnd = "16:" + base64url(iv(12B) || AES-256-GCM(key, iv, [time, nonce, path/], AAD="heybox-rnd:v16"))
```

- 固定 key 为网页包公开常量（见 `scripts/heybox_client.py` `_WRITE_RND16_KEY_B64`），非账号凭据。
- 加密由 `scripts/_aesgcm.py` 纯标准库实现（NIST 向量回归见 `tests/`），不引入三方加密库。
- 写请求的客户端参数与读请求不同：`web_version=3.0` 且去掉 `device_info` / `_notip`，实现见 `write_params()`。

## 已知限制

- 纯 HTTP 在高风控场景可能持续 `show_captcha`；需要时用真实浏览器（Chrome DevTools MCP）兜底。
- 扫码登录：`login-qrcode` 只拿到二维码内容（不轮询）；`login-wait` 输出二维码并轮询，
  「用 App 扫码」这一步需人工完成，成功后 `login-wait` 自动把 Cookie 写入 `assets/config.json`。
- 签名/参数随上游改版可能失效，修复点集中在 `hkey()` 与各 `PATH_*` 常量。
