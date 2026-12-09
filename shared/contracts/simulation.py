"""模拟测试邮件的类型与默认模板。"""

from __future__ import annotations

from datetime import datetime, timedelta

SIMULATION_KINDS: dict[str, dict[str, str]] = {
    "homework": {
        "label": "课程作业",
        "subject": "CIE6007 Machine Learning Homework 7 已发布",
        "sender": "课程老师",
        "body": "同学你好，CIE6007 Machine Learning 第 7 次作业已发布，请在 {deadline} 23:59 前提交到课程平台。",
    },
    "exam": {
        "label": "考试安排",
        "subject": "CIE6002 期末考试安排",
        "sender": "教务处",
        "body": "CIE6002 Matrix Analysis 期末考试安排在 {date} 10:00-12:00，地点为教学楼 A101，请提前 15 分钟到场。",
    },
    "lecture": {
        "label": "学术讲座",
        "subject": "SAI Academic Seminar: Multimodal Learning",
        "sender": "人工智能学院",
        "body": "人工智能学院将于 {date} 14:00 举办学术讲座，主题为 Multimodal Learning for Natural Interaction，欢迎师生参加。",
    },
    "activity": {
        "label": "校园活动",
        "subject": "校园音乐之夜活动邀请",
        "sender": "校园文化中心",
        "body": "本周 {date} 19:00 在学生活动中心举办校园音乐之夜，现场有乐队演出与互动环节，欢迎报名参加。",
    },
    "recruitment": {
        "label": "招聘实习",
        "subject": "暑期实习招聘宣讲会",
        "sender": "职业规划与发展处",
        "body": "暑期实习招聘宣讲会将于 {date} 15:00 举行，多家企业现场介绍岗位与招聘流程，欢迎同学参加。",
    },
    "payment": {
        "label": "缴费提醒",
        "subject": "学费/住宿费缴费提醒",
        "sender": "财务处",
        "body": "请尚未完成本学期学费/住宿费缴纳的同学，于 {deadline} 前完成缴费，以免影响注册与选课。",
    },
    "security": {
        "label": "账号安全",
        "subject": "账号安全提醒：检测到新的登录",
        "sender": "账号安全中心",
        "body": "你的账号刚刚在新设备上登录。如非本人操作，请立即修改密码并检查登录设备。",
    },
    "lost_found": {
        "label": "失物招领",
        "subject": "失物认领通知 | Lost and Found Claim Notice",
        "sender": "行政事务处",
        "body": "学生活动中心前台收到一件遗失物品（充电线），请失主携带有效证件前往认领。",
    },
    "newsletter": {
        "label": "普通资讯",
        "subject": "图书馆月度简报",
        "sender": "图书馆",
        "body": "图书馆本月简报：开放时间调整、新书推荐、数据库培训与期末复习空间安排，详见邮件正文。",
    },
    "custom": {
        "label": "自定义",
        "subject": "MailKit 模拟测试邮件",
        "sender": "MailKit 测试",
        "body": "这是一封用于测试邮件处理链路的模拟邮件。",
    },
}

DEFAULT_SIMULATION_KIND = "homework"


def simulation_kind(kind: str) -> dict[str, str]:
    return SIMULATION_KINDS.get(kind) or SIMULATION_KINDS[DEFAULT_SIMULATION_KIND]


def render_simulation_body(kind: str, now: datetime) -> str:
    definition = simulation_kind(kind)
    date = (now + timedelta(days=3)).strftime("%Y-%m-%d")
    deadline = (now + timedelta(days=2)).strftime("%Y-%m-%d")
    return definition["body"].format(date=date, deadline=deadline)
