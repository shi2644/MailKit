# 日程接口

服务地址示例：`http://127.0.0.1:8000`，所有接口都需要登录令牌。

```http
Authorization: Bearer <access_token>
Content-Type: application/json
```

## 批量创建日程

```http
POST /schedules
```

### 请求体

```json
{
  "items": [
    {
      "title": "参加人工智能讲座",
      "start": 1795687200,
      "end": 1795690800,
      "all_day": false,
      "urgency": "soon",
      "source": "email",
      "source_email_id": "3758d899-5f10-4bdc-b6ca-6ba591535e11",
      "notes": null,
      "reminders": [600]
    }
  ]
}
```

`items` 为数组，1–50 条。每条字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | string | 是 | 日程标题，1–200 字，首尾空白会被去掉 |
| `start` | integer | 是 | 开始时间，**秒级 Unix 时间戳**（0 – 4102444800，即 2100 年前） |
| `end` | integer/null | 否 | 结束时间，秒级时间戳；必须晚于 `start`。不传时：全天日程默认 +1 天，普通日程默认 +30 分钟 |
| `all_day` | boolean | 否 | 是否全天，默认 `false` |
| `urgency` | string | 否 | `urgent` / `soon` / `week` / `later`，默认 `week` |
| `source` | string | 否 | `email` / `manual`，默认 `manual`；`manual` 会忽略 `source_email_id` |
| `source_email_id` | string/null | 否 | 来源邮件 ID，最长 36 字符；`source=email` 时保存 |
| `notes` | string/null | 否 | 备注，最长 1000 字 |
| `reminders` | integer[]/null | 否 | 提醒（秒），最多 5 个 |

时间统一传时间戳，避免客户端与服务端时区不一致。小程序里按本地时区把
`yyyy-mm-dd` + `HH:mm` 转成秒级时间戳；服务端按 UTC 存储。

### 全天日程

```json
{
  "items": [
    {
      "title": "报名截止",
      "start": 1795622400,
      "end": 1795708800,
      "all_day": true,
      "urgency": "urgent",
      "source": "email",
      "source_email_id": "3758d899-5f10-4bdc-b6ca-6ba591535e11"
    }
  ]
}
```

- 开始为当天本地 `00:00`，结束为结束日期次日本地 `00:00`。
- 只传 `start` 时，服务端自动补 `end = start + 1 天`。
- 邮件时间节点只有日期、没有具体时刻时，小程序按全天日程提交。

### 响应

状态码 `201 Created`：

```json
{
  "items": [
    {
      "id": "0cf6c838-9ccd-4191-bd8b-7be43cf7d714",
      "title": "参加人工智能讲座",
      "start": 1795687200,
      "end": 1795690800,
      "all_day": false,
      "urgency": "soon",
      "status": "confirmed",
      "done": false,
      "source": "email",
      "source_email_id": "3758d899-5f10-4bdc-b6ca-6ba591535e11",
      "notes": null,
      "reminders": [600],
      "created_at": "2026-11-25T01:20:00Z",
      "completed_at": null
    }
  ]
}
```

### 错误

| 状态码 | 场景 |
|---|---|
| `401` | 未登录或令牌过期 |
| `422` | 字段缺失、标题为空、时间戳越界、`end <= start` |
| `500` | 服务端异常 |

## 其他日程接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/schedules?start=&end=` | 列出当前用户日程，可按时间窗口过滤 |
| `PATCH` | `/schedules/{id}` | 修改标题、时间、紧急度、备注或 `done` |
| `DELETE` | `/schedules/{id}` | 删除日程 |
| `POST` | `/schedules/parse` | 用日程 skill 把自然语言解析成事件 JSON |

`POST /schedules/parse` 请求体：

```json
{ "text": "下周三下午3点和导师开会，地点在图书馆一楼" }
```

响应：

```json
{
  "events": [
    {
      "title": "和导师开会",
      "start": "2026-12-02T15:00:00+08:00",
      "end": null,
      "all_day": false,
      "location": "图书馆一楼",
      "description": null,
      "timezone": "Asia/Shanghai"
    }
  ],
  "reason": null
}
```
