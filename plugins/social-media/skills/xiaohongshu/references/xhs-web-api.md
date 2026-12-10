# 小红书 Web 接口与签名说明

> 小红书 Web 端请求需要一整套加密头。本文件记录实现依据；具体算法在 `lib/crypto.py`，
> 指纹在 `lib/fingerprint.py`，已用参考实现的固定向量做字节级回归（`tests/test_crypto.py`）。

## 端点

| 用途 | 方法 | 路径 | 备注 |
| :- | :- | :- | :- |
| 搜索笔记 | POST | `/api/sns/web/v1/search/notes` | 需 `search_id`；命中 x-rap-param |
| 笔记详情 | POST | `/api/sns/web/v1/feed` | 需 `xsec_token`；命中 x-rap-param |
| 笔记评论 | GET | `/api/sns/web/v2/comment/page` | 需 `xsec_token` |
| 子评论 | GET | `/api/sns/web/v2/comment/sub/page` | 需 `note_id` + `root_comment_id` |
| 用户笔记 | GET | `/api/sns/web/v1/user_posted` | 命中 x-rap-param |
| 首页推荐 | POST | `/api/sns/web/v1/homefeed` | 命中 x-rap-param |
| 当前用户 | GET | `/api/sns/web/v2/user/me` | 需登录 Cookie |
| 点赞笔记 | POST | `/api/sns/web/v1/note/like` | 需登录（写操作） |
| 关注用户 | POST | `/api/sns/web/v1/user/follow` | 需登录（写操作） |
| 发表评论 | POST | `/api/sns/web/v1/comment/post` | 命中 x-rap-param（写操作，需登录） |
| 删评论 | POST | `/api/sns/web/v1/comment/delete` | 需登录（写操作） |
| 评论点赞/取消 | POST | `/api/sns/web/v1/comment/like` · `.../comment/dislike` | 需登录（写操作） |
| 阅读上报 | POST | `/api/sns/web/v1/note/metrics_report` | 需登录（营销向） |

域名统一为 `https://edith.xiaohongshu.com`。`expand`（短链展开）**不调用**上述业务接口，而是本地跟随
`xhslink.cn` 短链 302 并用正则解析 `note_id` / `xsec_token`（见 `lib/parse.py`）。

## 请求头

基础头（UA、Origin、Referer、sec-ch-ua 等）见 `lib/session.py` 的 `DEFAULT_HEADERS`。
每条请求由 `Signer.headers()` 动态注入：

| 头 | 含义 |
| :- | :- |
| `x-s` | 主签名，前缀 `XYS_`；由路径 + 参数/体 + a1 + loadts 计算 |
| `x-s-common` | 指纹编码（b1 + 固定字段经 RC4/自定义 Base64） |
| `x-rap-param` | 指纹事件载荷，仅命中 XRAP_URLS 的接口才有 |
| `x-b3-traceid` / `x-xray-traceid` | 追踪 ID（随机/序列号） |
| `x-t` | 毫秒时间戳 |

## Cookie

- `a1` / `webId`：访客身份。游客模式由脚本本地生成（时间戳 + 随机 + CRC32）。
- `web_session`：登录态（浏览器登录后复制）。
- `loadts`：进入网页的时间戳（毫秒），参与 x-s 计算。
- 其它：`webBuild`、`xsecappid`、`abRequestId` 等。

## 签名算法要点

### x-s
1. 路径 + query（GET）或路径 + 紧凑 JSON（POST）计算 MD5；
2. 组装 144 字节结构（固定前缀、随机数、时间戳、loadts、a1、appId、自研哈希等）；
3. 与固定 `XOR_KEY` 逐字节异或；
4. 自定义字母表 Base64 + 前缀 `mns0301_` 得到 x3；
5. 外层 `{x0,x1,x2,x3,x4}` 紧凑 JSON → URL 编码 → 自定义字母表 Base64，加前缀 `XYS_`。

### x-s-common
取指纹字段子集（`x33..x82`）→ 紧凑 JSON → **RC4**(`xhswebmplfbt`) → URL 编码还原字节 →
自定义字母表 Base64；外层字典 `x9` 为 CRC32 风格 `mrc` 值。

### x-rap-param
指纹事件按固定 `ORDER` 序列化成定长二进制记录 → 16 字节随机 key XOR →
**固定分组密码**（`lib/fixed_block_cipher.py`，查表实现）加密 → **fflate gzip**
（`lib/fflate_py.py`，与浏览器压缩字节一致，不能换成 zlib）→ 自定义帧头 + Base64。

## 响应处理

- `success: true` 或 `msg in {成功, ok}` 视为成功；
- 461/471：风控，按 `Verifytype` 区分扫码（124）/滑块（102）；
- 406：风控拦截；
- 「登录已过期/超时」→ LoginExpired；「无权限」「删除」「对方设置」等按语义归类。

## 输出 schema

`lib/parse.py` 将原始响应规整为稳定结构：
- 搜索项：`note_id, xsec_token, title, type, author, user_id, liked_count, cover`
- 笔记：`note_id, title, description, type, author, user_id, url, stats, images, video, tags`
- 评论：`comments[]{comment_id, content, author, like_count, sub_comments[]}, cursor, has_more`

## 匿名可用性（2026-12 直连实测）

签名头被上游接受、请求可返回 `success:true`，但**游客（无 `web_session`）结果基本为空或被风控**：
搜索返回空、详情/评论易 461/471。稳定取数需绑定登录 Cookie + 代理。

## 已知限制

- `note_type`：0=全部 1=视频 2=图文。
- 评论接口需要 `xsec_token`（来自详情/搜索结果的同名字段）。
- 上游改版可能导致签名失效，修复点集中在 `lib/crypto.py` 的常量与 `lib/fingerprint.py` 的字段表。
