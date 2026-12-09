# 邮箱助手 · MailKit

AI 邮件守门人：读完每一封邮件，只把真正需要你处理的事推到面前，其余安静归档，并把重要事项自动写进日程与提醒。

> **公开代码版**：已移除真实邮件数据、内网地址、部署记录与个人信息；示例数据为合成 / 演示数据。

> 命名说明：产品对外名称统一为 **MailKit**。容器名、数据库名、Redis key、
> 部署路径 `/opt/cove` 等沿用 `cove` 作为基础设施标识，避免影响线上数据与部署。

## 当前状态

- **需求基线**：产品展示 v1/v2 界面稿
- **已部署**：用户 API（公网 8000，含 SMTP 发信）、管理后台（含数据库看板）、PostgreSQL、Redis（阿里云香港 ECS）
- **已实现**：用户 API 的邮箱验证码登录/注册、当前用户资料、转发邮箱绑定/解绑
- **已实现**：微信原生小程序 15 个页面（产品展示 v2）：欢迎/登录注册/邮箱管理/引导/收件箱/邮件详情/日程/角色/助手/我的/画像，含悬浮 Tab 栏与苹果式动效；邮件、日程、画像为演示数据
- **已实现**：中心 QQ 邮箱 IMAP IDLE 实时监听 + 定时补拉 → 原始邮件写入 Redis 队列
- **已实现**：单封邮件处理流水线 `worker/app/pipeline/`：外层发件人/学号别名归属、完整邮件（含附件）入库、未绑定黑名单与留档
- **已实现**：Outlook 自动配置转发（Microsoft OAuth 设备码 + Graph 规则），待配置 Azure 应用 Client ID
- **已实现**：AI 研判 worker（DeepSeek + Prompt / few-shot + JSON schema 修复 + 缓存 + 推理留痕）
- **已实现**：Agent 编排（LLM 只路由 / 抽取，7 类白名单 handler）与 8 类 Agent 回归评测
- **待实现**：真实邮件列表接口与端到端全量上线；小程序端邮件 / 日程 / 画像仍为演示数据
- **文档版本**：v1.4（2026-12-09）

## 界面预览

| 欢迎 | 收件箱 |
|---|---|
| ![欢迎](docs/assets/showcase/v1/page_01.png) | ![收件箱](docs/assets/showcase/v1/page_06.png) |

## 工程结构

```text
邮箱助手/
├── server/                 # 用户 API（FastAPI，无长任务）
├── back/                   # 管理后台（Jinja2，只读 + 运营操作）
├── worker/                 # 后台任务：IMAP IDLE 接入、单封邮件处理、队列
├── shared/                 # 跨服务共用
│   ├── db/                 # ORM 模型、Alembic 迁移、连接
│   ├── mail/               # IMAP 客户端与 MIME 解析
│   ├── contracts/          # 状态枚举、队列主题
│   └── queue/              # Redis Streams 队列
├── miniprogram/            # 小程序（微信原生）：15 个页面，见 miniprogram/README.md
├── docs/                   # 产品、数据与设计文档
├── scripts/                # 部署脚本
└── docker-compose.yml      # api / back / postgres / redis / worker-ingest
```

依赖方向：`server`、`back`、`worker` → `shared`，反向不允许。

## 产品文档

完整文档中心见 **[docs/README.md](docs/README.md)**。

| 文档 | 内容 |
|---|---|
| [01 产品需求文档（PRD）](docs/01-产品需求文档-PRD.md) | 定位、目标、用户、范围、功能总览、指标 |
| [02 功能清单与版本范围](docs/02-功能清单与版本范围.md) | 52 项 P0、优先级、V1.0 范围 |
| [03 用户故事与验收标准](docs/03-用户故事与验收标准.md) | 28 个用户故事 + Given/When/Then |
| [04 信息架构与核心流程](docs/04-信息架构与核心流程.md) | 导航、19 个唯一页面、核心流程 |
| [05 页面规格说明书](docs/05-页面规格说明书.md) | S01–S20 逐页元素、交互、状态、埋点 |
| [06 数据模型与业务规则](docs/06-数据模型与业务规则.md) | 实体、AI 契约、30 条业务规则 |
| [07 非功能需求与合规](docs/07-非功能需求与合规.md) | 性能、安全、隐私、合规、AI 治理 |
| [Outlook 自动配置转发](docs/outlook-auto-forward.md) | Graph 委派权限、设备码、Azure 应用配置 |
| [无 Azure 应用的转发方案](docs/alternative-forwarding-setup.md) | 手动规则、Graph Explorer/PowerShell、第三方工具评估 |
| [学校管理员授权说明](docs/school-onboarding.md) | 给学校 IT：权限、数据处理、一键批准与撤销 |
| [手机配置转发指引](docs/phone-forwarding-guide.md) | 仅用手机创建 Outlook 收件箱规则 / Power Automate 代发 |
| [08 版本规划与待确认问题](docs/08-版本规划与待确认问题.md) | 路线图、待确认、变更规范 |
| [09 数据库设计](docs/09-数据库设计.md) | 21 张表、关系、索引、迁移 |

## 常用命令

```bash
# 用户 API / 管理后台（服务器）
cd /opt/cove
docker compose up -d

# 后台演示数据 + 批量模拟数据
docker compose run --rm back python -m back.scripts.seed_demo --reset
docker compose run --rm back python -m back.scripts.seed_mock --users 22 --reset

# Worker（配置 QQ IMAP 后启用）
docker compose --profile worker up -d worker-ingest

# 测试
cd back && ruff check . && python -m pytest -q
cd worker && ruff check . && python -m pytest -q
```

## 下一步

1. 在 `/opt/cove/.env` 填写 `IMAP_USERNAME` / `IMAP_PASSWORD`（QQ 授权码），启动 `worker-ingest`；
2. 实现绑定用户邮件的入库与 `mail.assess` 生产者（顺序见 `worker/app/pipeline/README.md`）；
3. 在服务器应用迁移 0004（`email_blacklist`、`unbound_emails`）；后续迁移再补 `ingestion_accounts`、`email_recipients`；
4. 接入 AI 研判与通知；
5. 域名就绪后切换 HTTPS 与官方推送。

## License

MIT
