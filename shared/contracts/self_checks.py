"""自检机制的静态说明。

自检由 worker-ingest 周期执行（执行代码在 `worker/app/selfcheck.py`），
管理后台按这里的 code 展示名称、说明与告警级别。新增自检时两处同步注册。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SelfCheckMeta:
    """一个自检机制的展示信息与运行参数。

    Attributes:
        code: 唯一标识，同时作为告警的 `check_code`。
        name: 管理后台展示的中文名称。
        description: 自检做什么、异常意味着什么。
        interval_seconds: 建议的运行周期（秒）。
        severity: 发现异常时的默认告警级别（warning / critical）。
    """

    code: str
    name: str
    description: str
    interval_seconds: int
    severity: str


SELF_CHECK_META: dict[str, SelfCheckMeta] = {
    "ingest_uid_lag": SelfCheckMeta(
        code="ingest_uid_lag",
        name="邮件拉取 UID 核查",
        description=(
            "对比中心邮箱当前最大 UID 与本地拉取游标。"
            "游标落后说明有新邮件没有被拉取入队（例如 IMAP 断连、"
            "超大邮件卡住会话），会触发告警；游标追上后自动关闭。"
        ),
        interval_seconds=180,
        severity="critical",
    ),
    "inbox_load_failure": SelfCheckMeta(
        code="inbox_load_failure",
        name="收件箱加载失败",
        description=(
            "小程序收件箱请求邮件列表失败或超时时，客户端主动上报。"
            "出现后检查网络、API /emails 响应与前端渲染量。"
        ),
        interval_seconds=0,
        severity="critical",
    ),
}
