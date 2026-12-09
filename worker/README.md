# MailKit Worker

后台任务进程：中心 QQ 邮箱实时监听、单封邮件处理、AI 研判消费与队列投递。
与 `server/`（用户 API）、`back/`（管理后台）共用 `shared/`。

## 当前范围（Phase 1 骨架）

- 中心 QQ 邮箱 **IMAP IDLE 实时监听**（服务端推送，不轮询）；
- 断线/IDLE 到期后按 UID 游标补拉，保证不漏邮件；
- UID 游标存 Redis；
- 原始邮件写入 Redis Streams 队列 `mail.ingested`；
- 转发邮件解析：`message/rfc822` 与 `.eml` 附件两种形式；
- 收件人归属识别：唯一 / 歧义 / 未识别三种结果；
- 单封邮件第一层解析：还原原始邮件、提取原始收件人；
- 归属：只认外层发件人（QQ 抬头显示的发件人，即用户绑定邮箱）；命中返回用户信息，
  未绑定地址 6 小时内 3 次进入黑名单，邮件原文写入 `unbound_emails` 留档；
- AI 研判消费者接口（`AssessmentConsumer`，处理函数由后续实现注入）。

尚未实现：绑定用户邮件入库、`mail.assess` 生产者、通知与定时任务。
单封邮件处理在 `app/pipeline/`，进度见该目录 README；迁移 0004 已生成、待应用。

### 队列消息格式（`mail.ingested`）

下游消费者按 `schema_version` 处理，新增字段保持向后兼容：

```json
{
  "schema_version": 1,
  "source": "qq:admin@qq.com",
  "mailbox": "INBOX",
  "uid": "1024",
  "raw_b64": "RnJvbTog...",
  "ingested_at": "2026-11-14T03:20:00+00:00",
  "size_bytes": 18342
}
```

- `uid` 是中心邮箱内的 IMAP UID，可用于幂等去重；
- `raw_b64` 是完整 RFC822 原文的 base64；
- `ingested_at` 为 UTC ISO8601；
- 消息格式定义在 `shared/contracts/queue_messages.py`。

## 目录

```text
worker/
├── app/
│   ├── core/           # 配置与日志
│   ├── ingest/         # IMAP 接入、增量拉取、游标
│   ├── pipeline/       # 单封邮件处理（解析、归属、入库、投递研判）
│   ├── ai/             # 研判队列消费骨架
│   ├── notify/         # 通知（Phase 2）
│   └── scheduler/      # 定时任务（Phase 2）
├── tests/              # 解析/归属/邮件工具测试
├── Dockerfile
└── requirements.txt
```

## 本地运行

在项目根目录：

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r worker/requirements-dev.txt

export PYTHONPATH="."
export REDIS_URL="redis://127.0.0.1:6379/0"
export IMAP_USERNAME="your-qq@qq.com"
export IMAP_PASSWORD="QQ邮箱授权码"    # 不是 QQ 密码

pytest worker/tests -q
python -m worker.app.ingest --check   # 只验证 QQ IMAP 连接与邮件数量
python -m worker.app.ingest --once    # 拉取一次并写入队列
python -m worker.app.ingest           # 持续 IDLE 监听
```

未配置 `IMAP_USERNAME` / `IMAP_PASSWORD` 时进程会以退出码 2 结束。

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DATABASE_URL` | 由 `POSTGRES_*` 拼接 | 数据库连接 |
| `REDIS_URL` | `redis://redis:6379/0` | 队列与游标 |
| `QUEUE_GROUP` | `cove-worker` | Redis 消费者组 |
| `QUEUE_CONSUMER` | `worker-1` | 消费者名称 |
| `IDLE_REISSUE_SECONDS` | `1500` | 主动重进 IDLE 的间隔，最小 60 秒 |
| `INGEST_BATCH_SIZE` | `20` | 单次补拉上限 |
| `IMAP_HOST` | `imap.qq.com` | QQ IMAP 地址 |
| `IMAP_PORT` | `993` | IMAP 端口 |
| `IMAP_USERNAME` | 空 | QQ 邮箱地址 |
| `IMAP_PASSWORD` | 空 | QQ 授权码（SecretStr） |
| `IMAP_MAILBOX` | `INBOX` | 拉取文件夹 |
| `IMAP_USE_SSL` | `true` | 是否使用 SSL |
| `LOG_LEVEL` | `INFO` | 日志级别 |

## Docker

`docker-compose.yml` 中的 `worker-ingest` 使用 `profiles: ["worker"]`，
默认部署不会启动：

```bash
docker compose --profile worker up -d worker-ingest
```

单实例约束：同一个中心邮箱只能有一个接入者（IDLE 监听）；多实例前必须加数据库/Redis 租约。

## 已知限制

- Phase 1 的队列消息携带 base64 原文，适合小规模验证；正式接入前应改为
  「原文入库/对象存储 + 消息只带 ID」；
- 尚未实现入库、归属写库与 `mail.assess` 生产者；
- 尚未接入数据库租约，`worker-ingest` 只能单实例运行；
- IDLE 连接断开后会指数退避重连，并自动补拉断线期间的邮件；这不是轮询。

## 边界

- Worker 不导入 `server.app` 或 `back.app`；
- 只依赖 `shared/`；
- 日志不记录邮件正文、附件或授权码。
