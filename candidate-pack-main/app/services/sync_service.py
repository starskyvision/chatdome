import uuid
from datetime import datetime

import structlog
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Message
from app.schemas import SyncMessagesRequest, SyncMessagesResponse, MessageResponse

logger = structlog.get_logger()

SYNC_PAGE_SIZE = 50


async def sync_messages(
    db: AsyncSession, req: SyncMessagesRequest
) -> SyncMessagesResponse:
    trace_id = str(uuid.uuid4())
    log = logger.bind(
        trace_id=trace_id,
        user_id=req.user_id,
        device_id=req.device_id,
        last_sync_timestamp=req.last_sync_timestamp.isoformat(),
        action="sync_messages",
    )

    stmt = (
        select(Message)
        .where(
            and_(
                (Message.sender_id == req.user_id) | (Message.receiver_id == req.user_id),
                Message.created_at > req.last_sync_timestamp,
            )
        )
        .order_by(Message.created_at.asc())
        .limit(SYNC_PAGE_SIZE + 1)
    )

    result = await db.execute(stmt)
    rows = result.scalars().all()

    has_more = len(rows) > SYNC_PAGE_SIZE
    messages = rows[:SYNC_PAGE_SIZE]

    log.info(
        "sync_messages_fetched",
        result="success",
        count=len(messages),
        has_more=has_more,
    )

    return SyncMessagesResponse(
        messages=[MessageResponse.model_validate(m) for m in messages],
        has_more=has_more,
    )


async def get_chat_history(
    db: AsyncSession,
    user_id: int,
    peer_id: int,
    before_msg_id: str | None = None,
    limit: int = 50,
) -> list[MessageResponse]:
    trace_id = str(uuid.uuid4())
    log = logger.bind(
        trace_id=trace_id,
        user_id=user_id,
        peer_id=peer_id,
        action="get_chat_history",
    )

    stmt = (
        select(Message)
        .where(
            ((Message.sender_id == user_id) & (Message.receiver_id == peer_id))
            | ((Message.sender_id == peer_id) & (Message.receiver_id == user_id))
        )
        .order_by(Message.created_at.desc())
        .limit(limit + 1)
    )

    if before_msg_id is not None:
        sub = select(Message.created_at).where(Message.msg_id == before_msg_id)
        stmt = stmt.where(Message.created_at < sub.scalar_subquery())

    result = await db.execute(stmt)
    rows = result.scalars().all()

    has_more = len(rows) > limit
    messages = rows[:limit]

    log.info("chat_history_fetched", result="success", count=len(messages), has_more=has_more)

    return [MessageResponse.model_validate(m) for m in reversed(messages)]
