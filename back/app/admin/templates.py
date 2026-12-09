"""管理后台模板环境：目录、过滤器与展示标签。"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from fastapi.templating import Jinja2Templates

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"
CST = timezone(timedelta(hours=8))


def _asset_version() -> str:
    """静态资源内容摘要；部署后强制浏览器拉取新的 CSS/JS。"""
    digest = hashlib.sha1()
    for name in ("admin.css", "admin.js"):
        path = STATIC_DIR / name
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(name.encode())
    return digest.hexdigest()[:12]


ASSET_VERSION = _asset_version()

DECISION_LABELS = {"push": "推送", "digest": "摘要", "archive": "归档"}
IMPORTANCE_LABELS = {
    "important": "重要",
    "normal": "普通",
    "low": "低",
    # 历史值：数据库刷新完成前仍可能读到，按新三档展示。
    "urgent": "重要",
    "medium": "普通",
}
STATUS_LABELS = {
    "pending": "待处理",
    "received": "已接收",
    "assessing": "研判中",
    "snoozed": "稍后提醒",
    "handled": "已完成",
    "archived": "已归档",
    "deleted": "已删除",
    "active": "正常",
    "paused": "已暂停",
    "success": "成功",
    "failed": "失败",
}
FEEDBACK_LABELS = {
    "rescue": "捞回重要邮件",
    "confirm": "确认判断",
    "wrong_archive": "误归档",
}
ACTION_LABELS = {
    "calendar_add": "加入日程",
    "remind": "设置提醒",
    "mark_done": "标记完成",
    "archive": "手动归档",
    "auto_archive": "过期自动归档",
    "ai_archive": "AI 归档",
    "ai_recommend": "AI 推荐",
    "not_interested": "不感兴趣",
    "restore": "恢复待处理",
    "important": "标为重要",
    "todo": "加入待办",
    "snooze": "稍后提醒",
    "complete": "标记完成",
    "delete": "删除",
}
FACT_CATEGORY_LABELS = {
    "identity": "身份",
    "preference": "偏好",
    "state": "状态",
    "goal": "目标",
    "constraint": "约束",
    "context": "上下文",
    "trait": "特征",
}
POLARITY_LABELS = {
    "like": "喜欢",
    "dislike": "不喜欢",
    "neutral": "中性",
}
IDENTITY_LABELS = {
    "student": "学生",
    "employed": "在职",
    "creator": "创作者",
    "founder": "创业者",
    "other": "其他",
}
STAGE_LABELS = {
    "undergrad": "本科",
    "master": "硕士",
    "phd": "博士",
    "none": "无",
}
RHYTHM_LABELS = {
    "morning": "上午",
    "evening": "晚上",
    "weekend": "周末",
    "anytime": "随时",
}
REMINDER_LABELS = {
    "important_instant": "重要即时",
    "daily_digest": "每日摘要",
    "quiet": "安静模式",
}
PROFILE_STATUS_LABELS = {
    "empty": "未填写",
    "draft": "草稿",
    "active": "已生效",
    "updating": "更新中",
}
EVENT_STATUS_LABELS = {
    "suggested": "待确认",
    "confirmed": "已确认",
    "done": "已完成",
    "cancelled": "已取消",
}
URGENCY_LABELS = {
    "urgent": "紧急",
    "today": "今天",
    "this_week": "本周",
    "later": "以后",
}
NOTIFICATION_STATUS_LABELS = {
    "scheduled": "计划中",
    "sent": "已发送",
    "suppressed": "已抑制",
    "failed": "失败",
    "clicked": "已点击",
}
NOTIFICATION_TYPE_LABELS = {
    "important_email": "重要邮件",
    "recommend_email": "AI推荐",
    "daily_digest": "每日摘要",
    "archive_digest": "归档简报",
    "event_reminder": "日程提醒",
    "snooze_due": "稍后提醒",
}
CONSENT_LABELS = {
    "terms": "服务条款",
    "privacy": "隐私政策",
    "email_processing": "邮件处理",
    "model_training": "模型训练",
    "notifications": "通知授权",
}
AUDIT_EVENT_LABELS = {
    "login": "登录",
    "mailbox_bind": "绑定邮箱",
    "mailbox_unbind": "解绑邮箱",
    "token_refresh": "刷新令牌",
    "data_export": "导出数据",
    "data_delete": "删除数据",
    "profile_update": "更新画像",
    "settings_update": "更新设置",
}
SOURCE_LABELS = {
    "email": "邮件",
    "manual": "手动",
    "nl": "自然语言",
    "system_import": "系统导入",
}
PLATFORM_LABELS = {"ios": "iOS", "android": "Android", "web": "Web"}
RESULT_LABELS = {"success": "成功", "failed": "失败", "denied": "拒绝"}
CHECK_STATUS_LABELS = {"ok": "正常", "alert": "异常", "error": "执行失败"}
SEVERITY_LABELS = {"warning": "警告", "critical": "严重"}
ALERT_STATUS_LABELS = {"active": "活动", "resolved": "已恢复"}
ANALYSIS_SOURCE_LABELS = {"cache": "哈希复用", "ai": "AI 研判"}
ROUTE_SOURCE_LABELS = {
    "rule": "规则命中",
    "llm": "模型判断",
    "legacy": "模型（旧格式）",
    "verdict": "短答确认",
    "state": "多轮状态",
    "fallback": "兜底",
}
CHAT_ROLE_LABELS = {"user": "用户", "assistant": "助手"}
ISSUE_STATUS_LABELS = {
    "open": "待处理",
    "resolved": "已处理",
    "ignored": "已忽略",
}
ISSUE_SOURCE_LABELS = {"app": "H5 / 小程序", "wechat": "服务号"}
FAILURE_SOURCE_LABELS = {"app": "H5 / 小程序", "wechat": "服务号"}
FAILURE_STAGE_LABELS = {
    "orchestrate": "编排异常",
    "route": "意图路由",
    "handler": "能力执行",
    "empty_reply": "空回复",
    "wechat_text": "服务号文本",
    "wechat_voice": "服务号语音",
    "wechat_api": "微信接口",
    "timeout": "超时",
}


def filesize(value: int | None) -> str:
    """把字节数格式化为易读大小。"""
    size = int(value or 0)
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def datetime_fmt(value: datetime | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """把时间转换到东八区后格式化；空值显示破折号。"""
    if value is None:
        return "—"
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(CST).strftime(fmt)


templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
# Jinja 的 tojson 默认 ensure_ascii=True，中文会输出成 \uXXXX，
# 后台展示 AI 研判 JSON（如 times.raw）时会像乱码；这里改为保留中文。
templates.env.policies["json.dumps_kwargs"] = {
    "ensure_ascii": False,
    "sort_keys": True,
}
templates.env.filters["filesize"] = filesize
templates.env.filters["dt"] = datetime_fmt
templates.env.globals.update(
    DECISION_LABELS=DECISION_LABELS,
    IMPORTANCE_LABELS=IMPORTANCE_LABELS,
    STATUS_LABELS=STATUS_LABELS,
    FEEDBACK_LABELS=FEEDBACK_LABELS,
    ACTION_LABELS=ACTION_LABELS,
    IDENTITY_LABELS=IDENTITY_LABELS,
    STAGE_LABELS=STAGE_LABELS,
    RHYTHM_LABELS=RHYTHM_LABELS,
    REMINDER_LABELS=REMINDER_LABELS,
    PROFILE_STATUS_LABELS=PROFILE_STATUS_LABELS,
    EVENT_STATUS_LABELS=EVENT_STATUS_LABELS,
    URGENCY_LABELS=URGENCY_LABELS,
    NOTIFICATION_STATUS_LABELS=NOTIFICATION_STATUS_LABELS,
    NOTIFICATION_TYPE_LABELS=NOTIFICATION_TYPE_LABELS,
    CONSENT_LABELS=CONSENT_LABELS,
    AUDIT_EVENT_LABELS=AUDIT_EVENT_LABELS,
    SOURCE_LABELS=SOURCE_LABELS,
    PLATFORM_LABELS=PLATFORM_LABELS,
    RESULT_LABELS=RESULT_LABELS,
    CHECK_STATUS_LABELS=CHECK_STATUS_LABELS,
    SEVERITY_LABELS=SEVERITY_LABELS,
    ALERT_STATUS_LABELS=ALERT_STATUS_LABELS,
    ANALYSIS_SOURCE_LABELS=ANALYSIS_SOURCE_LABELS,
    ROUTE_SOURCE_LABELS=ROUTE_SOURCE_LABELS,
    CHAT_ROLE_LABELS=CHAT_ROLE_LABELS,
    ISSUE_STATUS_LABELS=ISSUE_STATUS_LABELS,
    ISSUE_SOURCE_LABELS=ISSUE_SOURCE_LABELS,
    FACT_CATEGORY_LABELS=FACT_CATEGORY_LABELS,
    POLARITY_LABELS=POLARITY_LABELS,
    FAILURE_SOURCE_LABELS=FAILURE_SOURCE_LABELS,
    FAILURE_STAGE_LABELS=FAILURE_STAGE_LABELS,
    asset_version=ASSET_VERSION,
)
