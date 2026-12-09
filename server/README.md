# MailKit Server

Python 3.12 + FastAPI 用户 API。承载登录/注册、邮箱绑定与后续用户接口；
不承载长驻任务（IMAP 监听、AI 研判在 `worker/`）。

## 已实现接口

### 认证

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/auth/verification-codes` | 发送注册/登录验证码（6 位，10 分钟有效） |
| POST | `/auth/register` | 邮箱验证码注册，返回访问令牌与刷新令牌 |
| POST | `/auth/login` | 邮箱验证码登录 |
| POST | `/auth/refresh` | 轮换 refresh token |
| POST | `/auth/logout` | 撤销当前会话 |

- 访问令牌 15 分钟，refresh token 30 天；
- refresh token 只存哈希，刷新时轮换，旧 token 立即失效；
- 验证码只存 PBKDF2 哈希，同邮箱 60 秒内只能发一次、每小时最多 5 次。

### 邮箱绑定（转发方式）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/mailboxes/verification-codes` | 向待绑定邮箱发送验证码 |
| POST | `/mailboxes` | 校验验证码后绑定邮箱 |
| GET | `/mailboxes` | 当前用户已绑定邮箱 |
| DELETE | `/mailboxes/{id}` | 软解绑 |

尚未实现：微信/Apple 登录、OAuth/IMAP 绑定、邮箱默认项切换、审计日志。

## 本地运行

```bash
cd server
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

export AUTH_SECRET_KEY="至少 32 个字符"
export DATABASE_URL="postgresql+asyncpg://..."
# 或使用 POSTGRES_* 变量；发送验证码还需配置 SMTP_*

uvicorn app.main:app --reload
pytest -q
```

## 目录

```text
server/
├── app/
│   ├── api/
│   │   ├── deps.py              # 当前用户、数据库会话依赖
│   │   └── routers/             # auth / mailboxes / health
│   ├── core/                    # 配置、数据库、安全、异常、校验
│   ├── repositories/            # users / auth_sessions / codes / mailboxes
│   ├── schemas/                 # 请求与响应结构
│   ├── services/                # 认证、邮箱绑定、验证码发送
│   └── main.py
├── tests/                       # 接口测试（临时 SQLite + 假发送器）
├── Dockerfile
└── requirements.txt
```

ORM 表统一使用 `shared/db/models.py`，不在 `server/app/models/` 重复定义。

## Docker 部署

在项目根目录：

```bash
cp .env.example .env
# 配置 POSTGRES_PASSWORD、AUTH_SECRET_KEY、SMTP_*
bash scripts/deploy.sh
curl http://127.0.0.1:8000/health
```

API 只绑定 `127.0.0.1:8000`；外部访问通过 Nginx 或 SSH 隧道。
