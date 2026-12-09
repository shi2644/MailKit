# 单封邮件处理流水线（pipeline）

> 定位：`ingest` 只负责「把信收进来」；本包负责「处理每一封信」。
> 业务入口：[processor.py](processor.py)；进程入口：`python -m worker.app.pipeline`。
> 当前进度：队列消息 → 原始邮件 → 外层发件人归属 → 绑定用户完整邮件入库（含附件）、
> 未绑定黑名单与留档均已实现；`--once` 可处理当前积压后退出。研判投递待实现。
> 归属只认外层发件人（QQ 抬头显示的发件人，即用户绑定邮箱）；头块收件人是原邮件内容，不参与归属。
> 同一邮箱的学号/姓名两种地址：先按地址与已学别名匹配；未命中时从外层显示名
> （如 `Haoyu Shi (SSE,202600000)`）提取学号，在同一域名内唯一命中绑定邮箱后归属，
> 并把姓名地址写入 `mailbox_aliases`，后续邮件按别名精确匹配。

## 数据流

```text
Redis Stream: mail.ingested
        │  RawMailMessage（schema_version = 1）
        ▼
consumer.py        读取消息 → 调 processor → 成功才 ack
        ▼
processor.py       单封邮件处理编排（唯一业务入口）
        ├─ parser.py               第一层解析：还原原始邮件、提取收件人
        ├─ storage.py              绑定用户查询、未绑定邮件留档
        ├─ blacklist.py            未绑定地址 6h 内 3 次计数与黑名单
        └─ assessment_publisher.py 写 mail.assess（待实现）
        ▼
Redis Stream: mail.assess
        ▼
worker/app/ai/consumer.py    AI 研判（下游，已有骨架）
```

## 文件职责

| 文件 | 在这里写 | 不要写 |
|---|---|---|
| `consumer.py` | 读队列、校验 schema、ack/错误策略 | 解析邮件、SQL、业务规则 |
| `processor.py` | **单封邮件的处理顺序与分支** | SQL 细节、Redis API |
| `storage.py` | 邮件/附件写库、绑定用户查询、未绑定留档、幂等 | 归属规则、队列 |
| `blacklist.py` | Redis 6 小时计数与黑名单集合 | 数据库写入、业务分支 |
| `assessment_publisher.py` | `mail.assess` 消息契约与投递 | 模型调用、邮件正文 |
| `__main__.py` | 组装依赖、启动消费者 | 业务逻辑 |

## 建议实现顺序

按「先最小闭环，再补分支」推进，每一步都可独立验证：

1. **最小闭环（只处理 routed 邮件）**
   `consumer` 读一条 → `processor.process_first_layer` 用 `parse_forwarded_mail` 解析 →
   查到归属用户 → `storage` 写入 `emails` → ack。
   暂不做附件、不投递研判。
2. **投递 `mail.assess`**
   邮件提交后写队列，打通到 `worker/app/ai/consumer.py`。
3. **附件入库**
   从原始 MIME 中提取附件字节（现有 `parse_mail` 只有附件元数据）。
4. **ambiguous / unrouted**
   依赖迁移 0004 的 `ingestion_accounts`、`email_recipients`、归属状态。
5. **可观测性与重试**
   处理耗时、失败计数、PEL 重投（XAUTOCLAIM）。

## 幂等与一致性

- `mail.ingested` 是 at-least-once：游标在全部入队后才推进，崩溃/重试可能重复；
- 数据库唯一键 `(mailbox_id, provider_message_id)` 是去重依据；
- 重复消息视为处理成功，不重复插入、不重复投递研判；
- 顺序固定：**先提交入库，再投递 `mail.assess`**；
- 任何步骤失败都不 ack，等重试；入队幂等保证重试安全。

## 本包已有实现

| 能力 | 位置 |
|---|---|
| 剥转发壳、解析原始邮件 | `parser.py` |
| 收件人归属识别 | `router.py` |
| 完整邮件（正文/附件）写入 `emails` | `storage.save_email` |
| 未绑定计数、黑名单、留档 | `processor.resolve_inbound` |
| 队列消费与 ack 语义 | `consumer.IngestConsumer` |
| 进程入口（`--once` 可选） | `__main__.py` |

## shared 可复用件

| 能力 | 位置 |
|---|---|
| 队列消息契约 | `shared/contracts/queue_messages.py` |
| Redis Streams 队列 | `shared/queue/redis_streams.py` |
| ORM 模型 | `shared/db/models.py`（`Email`、`EmailAttachment`、`Mailbox`） |
| 数据库引擎/会话 | `shared/db/session.py` |

## 已知缺口（扩展前先确认）

- `RedisStreamQueue` 没有 XAUTOCLAIM/死信，未 ack 消息目前不会自动重投；
- 队列消息里的 `raw_b64` 适合小规模验证，正式接入前应改为「原文入库/对象存储 + 消息只带 ID」；
- ambiguous / unrouted 归属状态与 `ingestion_accounts` 尚未实现；
- 附件字节随 `email_attachments` 存库，大附件场景需要改为对象存储。

## 测试与部署

- 测试放 `worker/tests/test_pipeline_*.py`，`.eml` 样本放 `worker/tests/fixtures/`；
- 纯函数优先测；`consumer` 用假队列；`storage` 用测试库；
- 与 `worker-ingest` 共用镜像，作为独立服务运行（同一消费者组，可多实例）；
  接入进程（IDLE 监听）必须单实例，处理进程可按消费者组分摊。

## 边界

- 只依赖 `shared/` 与本包；`ingest/` 只负责把信收进来；
- 不导入 `server.app` / `back.app`；
- 日志不记录邮件正文、附件内容或授权码。
