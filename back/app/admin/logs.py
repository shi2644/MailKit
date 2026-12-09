"""各组件日志查询：通过 Docker Engine API 读取容器标准输出。

管理后台运行在 back 容器内，通过挂载的 `/var/run/docker.sock`（只读）
读取同机其它容器的日志；本地开发或未挂载 socket 时页面显示错误说明，
不影响后台其他功能。日志页面只展示最近若干行，不做持久化。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Protocol

logger = logging.getLogger(__name__)

LEVEL_FILTERS = {"all": "全部级别", "warning": "警告及以上", "error": "仅错误"}
TAIL_CHOICES = (100, 200, 500)
DEFAULT_TAIL = 200
#: 按级别筛选时多取一些原始行，避免筛选后行数过少。
_FILTER_TAIL_MULTIPLIER = 5
_MAX_FILTER_TAIL = 2000
_LEVEL_PATTERN = re.compile(r"\b(WARNING|ERROR|CRITICAL)\b")


@dataclass(frozen=True)
class LogComponent:
    """一个可查询日志的组件。

    Attributes:
        key: 页面 URL 中使用的标识。
        name: 展示名称。
        service: docker compose 中的服务名（按容器标签查找）。
        summary: 这个组件做什么、日志里都有什么。
        notes: 日志阅读说明（常见事件含义、排障提示）。
    """

    key: str
    name: str
    service: str
    summary: str
    notes: tuple[str, ...] = ()


LOG_COMPONENTS: tuple[LogComponent, ...] = (
    LogComponent(
        key="api",
        name="API 服务",
        service="api",
        summary=(
            "小程序后端的 FastAPI 服务（cove-api）：登录、邮箱绑定、"
            "邮件列表与详情、日程等接口。日志不含邮件正文与授权码。"
        ),
        notes=(
            "HTTP 访问日志由 uvicorn 输出，4xx/5xx 会出现在访问行中。",
            "接口异常以 ERROR 开头并带堆栈，用户只会收到中文提示。",
            "排查「小程序报错」时优先看这里的时间点与堆栈。",
        ),
    ),
    LogComponent(
        key="back",
        name="管理后台",
        service="back",
        summary=(
            "当前管理后台自身（cove-back）：页面渲染、数据库查询与登录会话。"
        ),
        notes=(
            "后台页面报错或模板渲染失败时，堆栈会出现在这里。",
            "登录失败不会记录密码，只记录必要的过程信息。",
        ),
    ),
    LogComponent(
        key="worker-ingest",
        name="邮件接入 Worker",
        service="worker-ingest",
        summary=(
            "中心 QQ 邮箱的 IMAP IDLE 实时监听与增量拉取（cove-worker-ingest）："
            "把新邮件写入 mail.ingested 队列，并周期执行自检。"
        ),
        notes=(
            "idle_connected：IMAP 已连接并进入 IDLE 实时监听。",
            "idle_push_received / idle_catch_up_completed：收到新邮件推送并完成补拉入队。",
            "imap_fetch_since_completed：一次增量拉取完成（count 为入队数量）。",
            "idle_session_failed / idle_periodic_catch_up_failed："
            "会话断开或补拉失败，会自动重连重试。",
            "self_check_completed：周期自检结果（check / status）。",
        ),
    ),
    LogComponent(
        key="worker-pipeline",
        name="邮件处理 Worker",
        service="worker-pipeline",
        summary=(
            "消费 mail.ingested 队列（cove-worker-pipeline）：还原转发邮件、"
            "归属用户、入库、正文哈希去重，并在需要时投递 AI 研判任务。"
        ),
        notes=(
            "mail_processed：一封邮件处理完成"
            "（user_id / email_id / duplicate / analysis_reused）。",
            "mail_message_invalid：消息体损坏，已记录并丢弃该条消息。",
            "mail_processing_failed / pipeline_consumer_error：处理或队列异常，消息会保留重试。",
            "test_binding_succeeded：邮箱绑定测试邮件识别成功。",
        ),
    ),
    LogComponent(
        key="postgres",
        name="PostgreSQL",
        service="postgres",
        summary=(
            "主数据库（cove-postgres）：邮件、日程、告警等全部业务数据。"
            "容器日志不包含业务数据内容。"
        ),
        notes=(
            "正常运行时主要是 checkpoint、连接建立等例行记录。",
            "出现 FATAL / ERROR 通常意味着连接耗尽、权限或磁盘问题。",
        ),
    ),
    LogComponent(
        key="redis",
        name="Redis",
        service="redis",
        summary=(
            "队列与游标存储（cove-redis）：mail.ingested 队列、UID 拉取游标、"
            "未绑定地址计数与黑名单。"
        ),
        notes=(
            "Ready to accept connections 表示启动完成。",
            "出现 OOM command not allowed 表示触发 maxmemory 保护，需要清理队列或调整内存。",
        ),
    ),
)
LOG_COMPONENTS_BY_KEY = {component.key: component for component in LOG_COMPONENTS}


class LogSource(Protocol):
    """容器日志读取接口；测试时注入假实现。"""

    def fetch(
        self, service: str, *, tail: int, level: str
    ) -> tuple[list[str], str | None]:
        """读取一个服务的最近日志。

        Args:
            service: docker compose 服务名。
            tail: 最多返回多少行。
            level: `all` / `warning` / `error`。

        Returns:
            `(日志行列表, 错误说明)`；成功时错误说明为 None。
        """
        ...


class DockerLogSource:
    """基于 Docker Engine API 的日志读取器。"""

    def fetch(
        self, service: str, *, tail: int, level: str
    ) -> tuple[list[str], str | None]:
        """读取一个服务的最近日志。

        Args:
            service: docker compose 服务名。
            tail: 最多返回多少行。
            level: `all` / `warning` / `error`。

        Returns:
            `(日志行列表, 错误说明)`；Docker 不可用时返回空列表与说明。
        """
        try:
            import docker
        except ImportError:
            return [], "当前环境未安装 docker 客户端，无法读取容器日志。"

        try:
            client = docker.from_env()
            containers = client.containers.list(
                all=True,
                filters={"label": f"com.docker.compose.service={service}"},
            )
        except docker.errors.DockerException:
            logger.warning(
                "docker_log_connect_failed", extra={"service": service}
            )
            return [], "无法连接 Docker（socket 未挂载或权限不足）。"

        if not containers:
            return [], f"未找到服务 {service} 的容器。"

        fetch_tail = (
            tail
            if level == "all"
            else min(tail * _FILTER_TAIL_MULTIPLIER, _MAX_FILTER_TAIL)
        )
        try:
            raw = containers[0].logs(tail=fetch_tail, timestamps=True)
        except docker.errors.DockerException:
            logger.warning(
                "docker_log_fetch_failed", extra={"service": service}
            )
            return [], "读取容器日志失败，请确认容器状态。"

        lines = [
            line
            for line in raw.decode("utf-8", errors="replace").splitlines()
            if line.strip()
        ]
        if level != "all":
            lines = [line for line in lines if _LEVEL_PATTERN.search(line)]
        return lines[-tail:], None


def get_log_source() -> LogSource:
    """FastAPI 依赖：返回容器日志读取器；测试时可覆盖。"""
    return DockerLogSource()
