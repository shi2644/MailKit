"""管理后台聊天记录与右侧 Agent 轨迹测试。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from back.app.main import app
from shared.db.models import ChatMessage, ChatSession, ChatTrace

BASE_TIME = datetime(2026, 12, 6, 3, 0, tzinfo=UTC)


async def _seed_chat() -> tuple[str, str, str]:
    """写入两轮对话，返回 (会话 ID, 第一条轨迹 ID, 第二条轨迹 ID)。"""
    async with app.state.test_session_factory() as session:
        chat = ChatSession(
            user_id="db-explorer-user",
            started_at=BASE_TIME,
            last_active_at=BASE_TIME + timedelta(minutes=10),
            summary="用户在安排明天的会议",
            state={"kind": "calendar_draft"},
        )
        session.add(chat)
        await session.flush()

        first_user = ChatMessage(
            session_id=chat.id,
            role="user",
            content="提醒我明天下午三点开会",
            created_at=BASE_TIME,
        )
        first_assistant = ChatMessage(
            session_id=chat.id,
            role="assistant",
            content="好的，日程已创建。",
            task="calendar",
            action="create",
            targets=[{"type": "schedule", "id": "event-1", "title": "开会"}],
            created_at=BASE_TIME + timedelta(minutes=5),
        )
        session.add_all([first_user, first_assistant])
        await session.flush()

        first_trace = ChatTrace(
            user_id="db-explorer-user",
            session_id=chat.id,
            message_id=first_assistant.id,
            task="calendar",
            action="create",
            route_source="llm",
            reason="用户要求新建日程",
            keyword="开会",
            confidence=0.92,
            route_ms=420,
            handler_ms=130,
            steps=[
                {"step": "context", "title": "上下文", "detail": "最近消息 2 条 · 摘要无"},
                {
                    "step": "route",
                    "title": "意图路由",
                    "detail": "llm · calendar/create · 关键词：开会",
                    "elapsed_ms": 420,
                },
                {
                    "step": "execute",
                    "title": "能力执行",
                    "detail": "calendar/create",
                    "elapsed_ms": 130,
                },
            ],
            llm_calls=[
                {
                    "seq": 1,
                    "purpose": "意图路由",
                    "model": "test-model",
                    "messages": [
                        {"role": "system", "content": "你是 MailKit 的调度器。"},
                        {"role": "user", "content": "提醒我明天下午三点开会"},
                    ],
                    "response": '{"task":"calendar","action":"create"}',
                    "error": None,
                    "latency_ms": 420,
                }
            ],
            reply="好的，日程已创建。",
            created_at=BASE_TIME + timedelta(minutes=5),
        )
        session.add(first_trace)

        second_user = ChatMessage(
            session_id=chat.id,
            role="user",
            content="谢谢",
            created_at=BASE_TIME + timedelta(minutes=8),
        )
        second_assistant = ChatMessage(
            session_id=chat.id,
            role="assistant",
            content="不客气。",
            task="chat",
            action="none",
            created_at=BASE_TIME + timedelta(minutes=10),
        )
        session.add_all([second_user, second_assistant])
        await session.flush()
        second_trace = ChatTrace(
            user_id="db-explorer-user",
            session_id=chat.id,
            message_id=second_assistant.id,
            task="chat",
            action="none",
            route_source="rule",
            reason="闲聊回复",
            confidence=1.0,
            route_ms=2,
            handler_ms=380,
            steps=[{"step": "result", "title": "执行结果", "detail": "已直接返回"}],
            llm_calls=[
                {
                    "seq": 1,
                    "purpose": "闲聊回复",
                    "model": "test-model",
                    "messages": [
                        {"role": "system", "content": "你是 MailKit 邮件助手。"},
                        {"role": "user", "content": "谢谢"},
                    ],
                    "response": "不客气。",
                    "error": None,
                    "latency_ms": 380,
                }
            ],
            reply="不客气。",
            created_at=BASE_TIME + timedelta(minutes=10),
        )
        session.add(second_trace)
        await session.commit()
        return chat.id, first_trace.id, second_trace.id


def test_chat_list_and_trace_dialogs(db_client) -> None:
    """列表可进入详情；每条助手回复都带独立的推理弹窗。"""
    session_id, first_trace_id, second_trace_id = asyncio.run(_seed_chat())

    listing = db_client.get("/admin/chats")
    assert listing.status_code == 200
    assert "聊天记录" in listing.text
    assert "数据库测试" in listing.text
    assert "查看对话与推理" in listing.text

    detail = db_client.get(f"/admin/chats/{session_id}")
    assert detail.status_code == 200
    # 最近的消息排在最上面。
    assert detail.text.index("不客气。") < detail.text.index("好的，日程已创建。")
    assert detail.text.index("谢谢") < detail.text.index("提醒我明天下午三点开会")
    assert "提醒我明天下午三点开会" in detail.text
    assert "好的，日程已创建。" in detail.text
    # 每条助手回复都有查看推理按钮，不再有常驻右栏。
    assert "查看推理" in detail.text
    assert detail.text.count("class=\"trace-modal\"") == 2
    assert f'data-trace-open="trace-modal-{first_trace_id}"' in detail.text
    assert f'data-trace-open="trace-modal-{second_trace_id}"' in detail.text
    assert 'class="chat-inspector"' not in detail.text
    # 两轮提示词与判断依据都已渲染，默认不自动弹窗。
    assert "用户要求新建日程" in detail.text
    assert "你是 MailKit 的调度器。" in detail.text
    assert "你是 MailKit 邮件助手。" in detail.text
    assert "data-auto-open" not in detail.text


def test_trace_query_auto_opens_dialog(db_client) -> None:
    """通过 ?trace= 进入时，只自动打开对应那一轮的弹窗。"""
    session_id, first_trace_id, _second_trace_id = asyncio.run(_seed_chat())

    detail = db_client.get(
        f"/admin/chats/{session_id}", params={"trace": first_trace_id}
    )
    assert detail.status_code == 200
    assert detail.text.count('data-auto-open="true"') == 1
    selected_dialog = detail.text.split(
        f'id="trace-modal-{first_trace_id}"', maxsplit=1
    )[1].split("</dialog>", maxsplit=1)[0]
    assert 'data-auto-open="true"' in selected_dialog
    assert "你是 MailKit 的调度器。" in selected_dialog

    # 无效 trace 参数不会误开任意弹窗。
    invalid = db_client.get(
        f"/admin/chats/{session_id}", params={"trace": "not-exist"}
    )
    assert invalid.status_code == 200
    assert "data-auto-open" not in invalid.text


def test_standalone_trace_board_removed(db_client) -> None:
    """独立的 Agent 流程板块已合并进聊天记录。"""
    assert db_client.get("/admin/agent-traces").status_code == 404


def test_chat_404(db_client) -> None:
    """不存在的会话返回 404。"""
    assert db_client.get("/admin/chats/not-exist").status_code == 404
