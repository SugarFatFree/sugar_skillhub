# sugar_skillhub

> **简介**：本仓库是一个 Claude Code 插件市场（marketplace），集中管理可复用 SKILL。当前含 1 个插件
> `social-media`（社交媒体内容与数据采集），下辖 `xiaoheihe`（小黑盒）与 `xiaohongshu`（小红书）两个 SKILL——
> 均为**纯 Python 标准库、零 pip 依赖**，请求签名在脚本内自行实现。可整插件安装，或按单个 skill 复制，Claude Code / Codex 通用。

## 仓库结构

```
sugar_skillhub/
├── .claude-plugin/                # marketplace 清单
│   └── marketplace.json          # 列出本仓库全部插件，供 /plugin marketplace add 使用
├── plugins/                       # 插件目录
│   └── social-media/             # 社交媒体内容与数据采集插件
│       ├── .claude-plugin/
│       │   └── plugin.json       # 插件配置（Claude Code 要求置于此）
│       ├── README.md             # 插件说明
│       └── skills/               # 技能列表（安装后自动发现）
│           ├── xiaoheihe/        # 小黑盒：帖子解析 / 游戏搜索 / 区价 / 史低
│           └── xiaohongshu/      # 小红书：搜索 / 笔记详情 / 评论 / 用户笔记
├── scripts/                       # 项目级脚本
│   ├── check_skillhub.py         # 仓库级 SKILL 规范硬门（提交/打包前跑）
│   ├── pack_skills.py            # Skill 与插件打包/同步脚本
│   └── tests/                    # 仓库级脚本的单元测试
├── CHANGELOG.md                   # 仓库级变更单一信源
├── output/                        # 打包产物（git 忽略）：skills/ 与 plugins/ 两子目录
├── .claude/CLAUDE.md              # 项目约定
└── README.md                      # 本文件
```

## Skill 目录结构规范

每个 skill 遵循统一的目录结构：

```
skill-name/
├── SKILL.md          # 必需：元数据（YAML frontmatter）+ 指令
├── scripts/          # 可选：跨平台脚本（Python 3.8+ 标准库）
├── references/       # 可选：参考文档
├── assets/           # 可选：模板、资源文件
├── lib/              # 可选（受控例外）：被 scripts/ 引用的共享库
└── tests/            # 可选（受控例外）：skill 自带单元测试，不进交付物
```

## 已集成的插件

本仓库含 **1 个插件、2 个 skill**。

### social-media（v0.1.0）- 社交媒体内容与数据采集插件

> **简介**：社交媒体内容与数据采集插件，含 2 个 SECURE skill，采集小黑盒帖子/游戏/价格与小红书笔记/评论，
> 均为纯标准库零依赖，风控时可用已登录浏览器（chrome-devtools-mcp）兜底。
>
> **适用范围**：面向运营 / 内容分析 / 开发者与 Bot 开发者；用于社媒内容聚合、价格监控、选题与舆情跟踪。

1. **xiaoheihe** (v0.1.0) - 小黑盒：帖子解析（标题/正文/图片/视频/话题/互动数）、游戏搜索、全球区价、历史价格（史低）、扫码登录态检查（纯标准库 hkey 签名）
2. **xiaohongshu** (v0.1.0) - 小红书：搜索笔记、笔记详情（标题/正文/图片/视频/互动）、评论、用户笔记、登录态（纯标准库 x-s / x-rap-param 全套签名，与浏览器参考实现逐字节对齐）

详见 [plugins/social-media/README.md](plugins/social-media/README.md)

## 安装

本仓库同时是一个 **Claude Code 插件市场（marketplace）**（清单在 `.claude-plugin/marketplace.json`）。

### 方式一：Claude Code —— 按插件安装（推荐）
```text
/plugin marketplace add <本仓库 git 地址>
/plugin install social-media@sugar-skillhub
/reload-plugins
```
安装后 skill 以命名空间前缀可用，例如 `/social-media:xiaoheihe`。

### 方式二：手动装单个 skill（Claude Code / Codex 通用）
```bash
cp -r plugins/social-media/skills/xiaoheihe    ~/.claude/skills/   # Claude Code 个人级
cp -r plugins/social-media/skills/xiaohongshu  ~/.claude/skills/
# Codex：拷到 ~/.codex/skills/ 或 <项目>/.codex/skills/
```

> 需要登录态时，按各 skill 的 `assets/config.example.json` → `config.json` 填 Cookie；真实 `config.json` 不入库。

## 打包与校验

```bash
python3 scripts/check_skillhub.py          # 仓库级规范硬门，退出码 0=无 Critical
python3 scripts/check_skillhub.py --json   # 供 Agent 解析
python3 scripts/pack_skills.py             # 打包到 output/
```

产物：
- `output/skills/{skill-name}.zip` — 每个 skill 的独立压缩包
- `output/plugins/{plugin-name}.zip` — 每个插件的标准插件包（含 plugin.json + README + 全部 skill）

## 版本历史

完整版本历史见 [CHANGELOG.md](CHANGELOG.md)。各插件当前版本号以 `plugins/{插件}/.claude-plugin/plugin.json` 为准。

## License

MIT
