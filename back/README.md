# MailKit Admin（管理后台）

内部质量监控台：查看用户资料、角色画像、绑定邮箱、邮件原文（含附件）与 AI 研判的完整推理过程，用于人工检查邮件处理质量并指导产品迭代。

## 当前范围（Phase 2）

- 管理员单账号登录（环境变量配置，bcrypt 校验）；
- 概览：用户 / 邮箱 / 邮件 / 画像 / 反馈 / 日程 / 通知与质量信号（紧急、低置信度、纠错）；
- 用户列表：完整邮箱、角色画像标签、邮箱与邮件计数；
- 用户详情：用户资料、全局画像、关注主题与权重、多个角色画像、多个绑定邮箱、
  日程、每日摘要、通知、设备与登录会话、同意记录、审计日志、最近邮件；
- 邮件分析列表：按用户、分流、重要性、反馈、日期、关键词筛选；
- 邮件详情：
  - 原始邮件正文（HTML 经服务端清洗后渲染）与纯文本；
  - 附件（图片可预览，其他类型下载）；
  - AI 结论：分流、重要性、分数、置信度、摘要、原因；
  - 提取字段：截止时间、待办、日程等；
  - 五步推理流程：解析 → 信号 → 画像匹配 → 打分 → 分流；
  - 命中理由、原始 JSON、用户反馈与动作。
- 数据库看板：列出全部数据表与行数，任意表分页浏览、按主键查看单行完整内容，
  附件/原始邮件等二进制列可下载；支持按全字段或指定字段模糊搜索，以及
  `/admin/database/search` 跨表搜索（命中表、行数与主键样例直达行详情；
  只读，表名来自 ORM 元数据白名单，LIKE 通配符已转义）；
- 按产品要求**不做脱敏**，展示完整邮箱与邮件内容。

## 本地运行

在项目根目录：

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r back/requirements-dev.txt

export DATABASE_URL="postgresql+asyncpg://cove:password@127.0.0.1:5432/cove"
export ADMIN_EMAIL="admin@example.com"
export ADMIN_PASSWORD_HASH="$(python -m back.scripts.hash_password)"
export SESSION_SECRET="$(openssl rand -base64 32)"
export PYTHONPATH="."

alembic -c alembic.ini upgrade head
python -m back.scripts.seed_demo --reset          # 3 个精修演示用户
python -m back.scripts.seed_mock --users 12 --reset  # 批量模拟用户

uvicorn back.app.main:app --reload --port 9000
```

访问 `http://127.0.0.1:9000/admin`。

## 测试

```bash
cd back
ruff check .
python -m pytest -q
```

测试覆盖登录、邮箱/画像/附件查询、推理步骤与邮件 HTML 清洗。

## Docker / 服务器

在项目根目录：

```bash
cp .env.example .env
# 编辑 .env：POSTGRES_PASSWORD、ADMIN_EMAIL、ADMIN_PASSWORD_HASH、SESSION_SECRET
bash scripts/deploy.sh
```

端口绑定在 `docker-compose.yml` 的 `back` 服务中配置：

- 默认公网访问：`0.0.0.0:9000:9000`，必须用安全组限制来源 IP；
- 仅本机访问：改回 `127.0.0.1:9000:9000`，通过 SSH 隧道：

```bash
ssh -L 9000:127.0.0.1:9000 root@<server>
# 浏览器打开 http://127.0.0.1:9000/admin
```

演示数据（会先删除旧演示数据）：

```bash
docker compose run --rm back python -m back.scripts.seed_demo --reset
docker compose run --rm back python -m back.scripts.seed_mock --users 12 --reset
```

`seed_mock` 支持 `--users N` 与 `--seed S`，固定种子可复现；所有模拟用户邮箱以
`mock` 开头，重置时只清理这些用户。

## 环境变量

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | 可选；`postgresql+asyncpg://...`。不填则用下面 5 个 `POSTGRES_*` 拼接 |
| `POSTGRES_HOST` | 数据库主机，Docker 内为 `postgres` |
| `POSTGRES_PORT` | 数据库端口，默认 `5432` |
| `POSTGRES_DB` | 数据库名 |
| `POSTGRES_USER` | 数据库用户 |
| `POSTGRES_PASSWORD` | 数据库密码；会做 URL 编码，允许特殊字符 |
| `ADMIN_EMAIL` | 管理员登录邮箱 |
| `ADMIN_PASSWORD_HASH` | bcrypt 哈希；用 `python -m back.scripts.hash_password` 生成 |
| `SESSION_SECRET` | 至少 32 字符；用于签名会话 cookie |
| `SESSION_HTTPS_ONLY` | 本地/SSH 隧道用 `false`；公网 HTTPS 用 `true` |

> bcrypt 哈希包含 `$`，写入 `.env` 时建议用单引号包起来，例如
> `ADMIN_PASSWORD_HASH='$2b$12$...'`，避免 Compose 把它当成变量插值。

## 数据与安全

- 后台展示完整邮件内容，仅限授权管理员使用；不要截屏、转发或导出到外部。
- 邮件 HTML 属于不可信输入，渲染前经 `nh3` 清洗（移除脚本、事件属性、表单与危险链接）。
- 附件下载：图片 inline 预览；其他类型强制 `Content-Disposition: attachment`，并带 `X-Content-Type-Options: nosniff`。
- 当前为 HTTP 访问；上线域名后应切换 Nginx + HTTPS，并设置 `SESSION_HTTPS_ONLY=true`。
- 后续加运营角色时，补 TOTP、角色权限、审计日志与数据保留策略。
