# 第三方代码与技能

本客户端包含 Anthropic `frontend-design` 技能，来源固定为：
https://github.com/anthropics/skills/tree/41bbe19d1a1a7eaab5e7bb9050a417e5c6cffc8f/skills/frontend-design

原始 `SKILL.md` 与 Apache-2.0 许可证未改动，位于 `vendor/anthropic-frontend-design/`，亦包含在 `frontend-design.skill.zip`。`SOURCE.json` 记录来源与 SHA256。

TeamAgent 的设计执行器、浏览器预览、独立视觉审阅和质量门槛由本项目实现，不是 Claude Code 私有执行内核。使用的模型仍由用户配置。

可选视觉预览依赖 Playwright 1.56.0（Apache-2.0）和其管理的 Chromium；通过本地端安装按钮或 `--install-preview` 安装，依赖各自许可证随其发行包提供。
# TeamAgent Studio 1.5 additions

The following MIT-licensed design references are distributed unmodified in
`design-library.zip`. `SOURCE.json` records repositories, pinned commits and
per-file SHA-256 values. Each source's LICENSE is included in its own folder.

- Trystan-SA/claude-design-system-prompt, commit
  `3c3ddb07d7aa3fef051d83608596470c95cfd8fe`. Community-collected prompts and
  design workflows; this is not Anthropic's private Claude Code implementation.
- nextlevelbuilder/ui-ux-pro-max-skill, commit
  `28b3b8dee8c976df4fa3e94aed4e092ad43fcb03`. UI/UX search data, search scripts,
  design references, and the merged Website Design Stack workflow. Its full
  license and data provenance files are included. Font names are recommendations;
  font binaries are not distributed here.

Microsoft Playwright MCP (https://github.com/microsoft/playwright-mcp),
Apache-2.0, is an optional npm dependency pinned to `@playwright/mcp@0.0.83`.
It is installed separately into the user's `.teamhub/playwright-mcp` folder,
with upstream package metadata and license. Node.js 18+ is required. The MCP
adapter exposes bounded local test-page interactions. Allowed-origin flags
are not a security sandbox, and redirects may leave the allowed origin before
the adapter detects the reported URL. Only use synthetic test pages/data.

Reusable experience draws on EvoMap/EvoX's method/result/boundary/feedback
ideas, documented at https://evomap.ai/evox/docs/features-reusable-experience
and https://github.com/EvoMap/evolver. No EvoX code is embedded, no external
EvoMap network is connected, and GEP compatibility is not claimed.


Forge 1.0 (TeamAgent 1.8) independently implements bounded strategy records,
execution evidence, retrieval, review gates, and event history. Sources reviewed
2026-10-28 include EvoMap's Genes, Capsules, Evolution events and Self-evolution
pages under https://evomap.ai/evox/docs/. No Evolver source is copied or bundled;
its GPL-licensed implementation is not a dependency. Forge uses its own
teamagent.forge/1 schema, not GEP or GDI. There is no EvoMap network integration,
credit settlement, or inherited benchmark result.

The independent Windows application window uses pywebview 6.2.1 (BSD-3-Clause,
https://github.com/r0x0r/pywebview), installed separately with its upstream
Python dependencies and licenses. Microsoft Edge WebView2 is the system web
rendering runtime. This is a native application window, with no external browser
launch on startup. Forge's optional cross-team registry belongs to this Hub
service; it does not publish to EvoMap or any other third-party network.
