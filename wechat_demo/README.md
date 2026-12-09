# 服务号对话 Demo（独立模块）

目标：先跑通「服务号服务器配置 → 用户发消息 → 5 秒内被动回复」的最小闭环。

> 部署说明与运维记录不在公开仓库中。

这个目录与主项目完全隔离：

- 不 import `server/`、`shared/`、`miniprogram/`；
- 有自己的 `pyproject.toml`、测试和端口（8100）；
- 删掉整个 `wechat_demo/` 不会影响主项目。

当前支持两种模式：

- **独立 demo 模式**：只做明文被动回复，不需要 AppID/AppSecret；
- **接入主项目 agent 模式**：文本消息经服务号 `user/info` 取 UnionID，再调用主项目
  `POST /internal/chat/command`，结果用客服消息异步回复。需要服务号 AppID/AppSecret、
  `CHAT_API_URL`、`INTERNAL_API_TOKEN`。

> 身份共享有两条路：
> 1. **UnionID（自动）**：小程序与服务号绑定同一个微信开放平台账号；
> 2. **绑定码（兜底）**：服务号发「绑定」拿 6 位码，小程序「我的 → 绑定服务号」输入。
>    不需要开放平台，已有邮箱账号也能绑。

## 目录

```text
wechat_demo/
├── app/
│   ├── config.py   # 环境变量
│   ├── wechat.py   # 验签、XML 解析、回复 XML
│   ├── bot.py      # demo 回复逻辑
│   └── main.py     # FastAPI 路由
├── tests/          # 验签/解析/路由测试
├── .env.example
├── pyproject.toml
└── README.md
```

> 本 demo 的 Python 包名是 `app`，请使用它自己的 `.venv`；不要安装到主项目环境，避免和 `server/app` 冲突。

## 1. 本地启动

在 Git Bash 中：

```bash
cd wechat_demo
python -m venv .venv
source .venv/Scripts/activate
pip install -e ".[dev]"
cp .env.example .env
```

编辑 `.env`，把 `WECHAT_TOKEN` 换成你自己的随机字符串（3-32 位字母/数字），例如：

```dotenv
WECHAT_TOKEN=change-me
```

启动：

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8100
```

自检：

```bash
curl http://127.0.0.1:8100/health
# {"ok":true}
```

跑测试：

```bash
pytest -q
```

## 2. 暴露一个公网 HTTPS 地址

微信服务器配置只接受 80/443 端口，本地 8100 需要做内网穿透。任选一种：

```bash
# Cloudflare Tunnel（推荐，免费，给 https://xxx.trycloudflare.com）
cloudflared tunnel --url http://localhost:8100

# 或 ngrok
ngrok http 8100
```

拿到形如 `https://xxxx.trycloudflare.com` 的地址，后面配置 URL 时加上 `/wechat`：

```text
https://xxxx.trycloudflare.com/wechat
```

> 免费隧道每次重启域名会变，变了要回服务号后台改 URL。

## 3. 服务号后台配置

微信公众平台 → 设置与开发 → 基本配置 → 服务器配置：

| 字段 | 填什么 |
|---|---|
| URL | `https://xxxx.trycloudflare.com/wechat` |
| Token | 与 `.env` 的 `WECHAT_TOKEN` 完全一致 |
| EncodingAESKey | 点「随机生成」即可（明文模式不使用） |
| 消息加解密方式 | **明文模式** |

然后：

1. 点「提交」，微信会请求 `GET /wechat?signature=...&echostr=...`；demo 验签后原样返回 `echostr`，应提示保存成功；
2. 点「启用」；
3. 用微信关注这个服务号，发送「你好」「时间」「帮助」测试。

> **注意**：启用服务器配置会接管这个服务号的消息。如果这个号已经有线上系统在用，先在测试服务号/测试号上验证，避免把线上回复打断。

## 4. Demo 能回什么

| 用户发送 | 回复 |
|---|---|
| 你好 / hi / hello | 打招呼 |
| 时间 / 现在几点 | 当前时间（Asia/Shanghai） |
| 提醒我 明天 9 点开会 | 回执，并说明 demo 暂未落库 |
| 帮助 / help | 指令列表 |
| 其他文字 | 原样回显 |
| 语音/图片/位置 | 提示暂不支持 |

关注事件（subscribe）会收到欢迎语；菜单点击事件会回显 `EventKey`。

## 5. 常见问题

**保存配置提示“签名错误”/ 403**

- `.env` 里的 `WECHAT_TOKEN` 与后台 Token 不一致；
- 改完 `.env` 没重启 uvicorn；
- 后台 URL 少了 `/wechat`，或隧道域名已变化。

**POST 返回 400 “只支持明文模式”**

- 后台「消息加解密方式」选成了安全模式/兼容模式；改成**明文模式**再启用。

**微信提示“该公众号提供的服务出现故障”**

- 隧道断了，或本地 8100 没起来；
- 先 `curl https://xxxx.trycloudflare.com/health` 确认公网可达；
- 被动回复必须 5 秒内完成；这个 demo 是即时回复，正常不会超时。

**启用后原来的自动回复/菜单失效**

- 服务器配置启用后会接管消息；这是预期行为。测试完可以停用/恢复原配置。

## 6. 下一步（不在本 demo 范围）

跑通后，按这个顺序接：

1. **客服消息**：需要 AppID/AppSecret 换 access_token，`/cgi-bin/message/custom/send`，注意 48 小时/5 条窗口；
2. **客服输入状态**：`/cgi-bin/message/custom/typing`，做出“对方正在输入”；
3. **接入主项目编排器**：设置 `CHAT_API_URL`、`INTERNAL_API_TOKEN`，
   服务号文本会走与小程序相同的 agent 编排；
4. **订阅通知**：`/cgi-bin/message/subscribe/bizsend`，做 48 小时外的到点提醒；
5. **语音**：下载语音 `MediaId` → ASR → 再走编排器。

## 7. 安全说明

- 本 demo 用明文模式，只适合本地/测试；上线请改安全模式并实现 AES 解密。
- 不要把 `.env` 提交到仓库；`WECHAT_TOKEN` 用随机值。
- 当前日志只记录消息类型/openid，不记录消息正文；接入正式业务后注意隐私与内容审核。
