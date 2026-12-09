"""服务端测试夹具；使用临时 SQLite 与假验证码发送器。"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator

# Settings 在 import 时实例化，必须先设置测试环境变量。
os.environ.setdefault(
    "AUTH_SECRET_KEY",
    "test-secret-key-at-least-32-characters-long",
)
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
# 这些值可能由容器环境注入为空字符串，测试必须强制覆盖。
os.environ["OAUTH_TOKEN_ENCRYPTION_KEY"] = (
    "lDlqArVD6BSEizT3LJB8Sbn0V11A4Bn_nriaijTQ-zY="
)
os.environ["MICROSOFT_CLIENT_ID"] = "test-microsoft-client"
os.environ["MICROSOFT_TENANT"] = "common"
os.environ["CENTRAL_FORWARD_ADDRESS"] = "cove@example.com"

import pytest
from fastapi.testclient import TestClient
from shared.db.models import (
    AgentFailure,
    AgentIssueReport,
    AnalysisEvaluation,
    ArchiveDigest,
    AuthSession,
    Base,
    CalendarCaldavAccount,
    CalendarEvent,
    CalendarFeed,
    ChatMessage,
    ChatSession,
    ChatTrace,
    Device,
    Email,
    EmailAction,
    EmailAssessment,
    EmailAttachment,
    EmailFeedback,
    EmailSimulationRun,
    Mailbox,
    MailboxAlias,
    MailboxOAuthCredential,
    MailboxTestBinding,
    Notification,
    OAuthFlow,
    Plan,
    PlanItem,
    ProfileChange,
    ProfileEvidence,
    ProfileFact,
    ProfileTopic,
    ReminderSubscription,
    Topic,
    TopicAlias,
    User,
    UserProfile,
    VerificationCode,
    WeChatBindCode,
)
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.db import get_db_session  # noqa: E402
from app.main import app  # noqa: E402
from app.services.binding_test_sender import (  # noqa: E402
    get_binding_test_sender,
)
from app.services.code_sender import get_code_sender  # noqa: E402


class FakeCodeSender:
    """记录验证码与测试邮件编号而不真正发信。"""

    def __init__(self) -> None:
        self.codes: dict[tuple[str, str], str] = {}
        self.test_tokens: dict[str, str] = {}

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.codes[(email, purpose)] = code

    def latest(self, email: str, purpose: str) -> str:
        """返回最近一次发送的验证码。"""
        return self.codes[(email, purpose)]

    async def send_test(self, email: str, token: str) -> None:
        """记录绑定测试邮件编号。"""
        self.test_tokens[email] = token

    def latest_test(self, email: str) -> str:
        """返回最近一次绑定测试编号。"""
        return self.test_tokens[email]


@pytest.fixture
def api_factory(
    tmp_path,
) -> Iterator[
    tuple[TestClient, FakeCodeSender, async_sessionmaker[AsyncSession]]
]:
    """提供 TestClient、假发送器与会话工厂（需要预置数据时使用）。"""
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
    engine = create_async_engine(database_url, poolclass=NullPool)

    async def create_tables() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(
                Base.metadata.create_all,
                tables=[
                    User.__table__,
                    Device.__table__,
                    AuthSession.__table__,
                    VerificationCode.__table__,
                    Mailbox.__table__,
                    MailboxAlias.__table__,
                    MailboxTestBinding.__table__,
                    OAuthFlow.__table__,
                    MailboxOAuthCredential.__table__,
                    CalendarFeed.__table__,
                    CalendarEvent.__table__,
                    CalendarCaldavAccount.__table__,
                    Email.__table__,
                    EmailAttachment.__table__,
                    EmailAction.__table__,
                    EmailAssessment.__table__,
                    EmailFeedback.__table__,
                    Topic.__table__,
                    TopicAlias.__table__,
                    ProfileTopic.__table__,
                    UserProfile.__table__,
                    ProfileFact.__table__,
                    ProfileEvidence.__table__,
                    ProfileChange.__table__,
                    ChatSession.__table__,
                    ChatMessage.__table__,
                    ChatTrace.__table__,
                    AgentIssueReport.__table__,
                    AgentFailure.__table__,
                    AnalysisEvaluation.__table__,
                    WeChatBindCode.__table__,
                    Notification.__table__,
                    ArchiveDigest.__table__,
                    EmailSimulationRun.__table__,
                    Plan.__table__,
                    PlanItem.__table__,
                    ReminderSubscription.__table__,
                ],
            )

    asyncio.run(create_tables())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    sender = FakeCodeSender()

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_code_sender] = lambda: sender
    app.dependency_overrides[get_binding_test_sender] = lambda: sender

    with TestClient(app) as client:
        yield client, sender, session_factory

    app.dependency_overrides.clear()
    asyncio.run(engine.dispose())


@pytest.fixture
def api(api_factory) -> Iterator[tuple[TestClient, FakeCodeSender]]:
    """提供带临时数据库和假发送器的 TestClient。"""
    client, sender, _ = api_factory
    yield client, sender
