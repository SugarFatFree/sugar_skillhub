# 项目约定

本仓库是 **Claude Code 插件市场（marketplace）+ SKILL 集合**，结构与规范参考 `znhu_skillhub`。
新增 / 修改 SKILL 与插件前先读本文件。

## 仓库结构

- `.claude-plugin/marketplace.json`：仓库级 marketplace 清单，列出全部插件（`/plugin marketplace add` 的入口）。
- `plugins/<plugin>/.claude-plugin/plugin.json`：插件清单，`version` 是插件版本**单一信源**。
- `plugins/<plugin>/skills/<skill>/`：每个 SKILL 自包含、可单独复制。
- `plugins/<plugin>/README.md`：插件说明，须标注每个 SKILL 的「👥 目标人群」（每块非空白 200~400 字）。
- `scripts/check_skillhub.py`：仓库级规范硬门，提交前必跑，退出码 0 = 无 Critical。
- `scripts/pack_skills.py`：打包到 `output/`（`skills/` 单包 + `plugins/` 整插件包）。

## Skill 目录结构规范

```
skill-name/
├── SKILL.md          # 必需：YAML frontmatter（name, description）+ 指令
├── scripts/          # 可选：跨平台脚本，Python 3.8+，仅标准库
├── references/       # 可选：参考文档
├── assets/           # 可选：模板/资源（如 config.example.json）
├── lib/              # 可选（受控例外）：被 scripts/ import 的共享库
└── tests/            # 可选（受控例外）：skill 自带单测，开发期用，不进交付物
```

- 禁止 `templates/`、`reference/`（单数）、`shared/` 等非标准目录名。
- `scripts/` 与 `lib/` 的 Python 只允许标准库（本仓库定位「零 pip 依赖」）；Node 侧 0 外部包。
- 测试跑法：`cd <skill> && python3 -m unittest discover -s tests -p 'test_*.py'`
  （**不加** `-t .`，`tests/` 无 `__init__.py`）。
- 跨 skill 引用禁止（不得 `../other-skill/...`）；每个 skill 必须能单独复制走。

## 内容与安全约定

- 各 SKILL 的登录 Cookie / 密钥等敏感信息只走 `assets/config.json`（不入库，根 `.gitignore` 已忽略）
  / 环境变量 / CLI 参数；仓库内只提交 `config.example.json` 模板。
- 签名常量（如小红书字母表、XOR key、固定表）来自公开前端包，非账号凭据；来源与许可见
  `plugins/social-media/skills/xiaohongshu/references/credits.md`。
- 采集类 SKILL 必须在 SKILL.md 与 README 中标注合规提示（遵守平台条款、控制频率）。
- 参考 Playwright 的能力优先改为「纯标准库 HTTP + 可选 chrome-devtools-mcp 兜底」，见各 skill 的
  `references/browser-fallback.md`。

## 版本与发布

- 改插件内任意 skill 时，同步更新该 skill 在 `plugin.json` 的 `version`、插件 `version`、
  `.claude-plugin/marketplace.json` 的 `version`、以及根 README / 插件 README 的版本声明（硬门会校验一致性）。
- 版本变更逐条记入 `CHANGELOG.md`。
- 提交/打包前跑 `python3 scripts/check_skillhub.py`，再 `python3 scripts/pack_skills.py`。
