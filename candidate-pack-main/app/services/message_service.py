import uuid

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Message, MessageStatus
from app.schemas import SendMessageRequest

logger = structlog.get_logger()


async def send_message(db: AsyncSession, req: SendMessageRequest) -> Message:
    trace_id = str(uuid.uuid4())
    log = logger.bind(
        trace_id=trace_id,
        client_msg_id=req.client_msg_id,
        sender_id=req.sender_id,
        receiver_id=req.receiver_id,
        device_id=req.device_id,
        action="send_message",
    )

    existing = await _find_by_client_msg_id(db, req.client_msg_id)
    if existing is not None:
        log.info("duplicate_client_msg_id", result="return_existing", status=existing.status)
        return existing

    message = Message(
        client_msg_id=req.client_msg_id,
        sender_id=req.sender_id,
        receiver_id=req.receiver_id,
        content=req.content,
        status=MessageStatus.PENDING.value,
        trace_id=trace_id,
        version=1,
    )
    db.add(message)
    await db.commit()
    await db.refresh(message)

    log.info("message_created", result="success", msg_id=str(message.msg_id))

    updated = await _transition_status(
        db, message, MessageStatus.SENDING, trace_id
    )

    try:
        _simulate_delivery(updated)
        updated = await _transition_status(
            db, updated, MessageStatus.SUCCESS, trace_id
        )
        log.info("message_delivered", result="success")
    except Exception:
        updated = await _transition_status(
            db, updated, MessageStatus.FAILED, trace_id
        )
        log.error("message_delivery_failed", result="failed")

    return updated


async def _find_by_client_msg_id(
    db: AsyncSession, client_msg_id: str
) -> Message | None:
    stmt = select(Message).where(Message.client_msg_id == client_msg_id)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def _transition_status(
    db: AsyncSession,
    message: Message,
    target_status: MessageStatus,
    trace_id: str,
) -> Message:
    current = MessageStatus(message.status)

    if not current.can_transition_to(target_status):
        logger.warning(
            "invalid_status_transition",
            trace_id=trace_id,
            msg_id=str(message.msg_id),
            current_status=current.value,
            target_status=target_status.value,
        )
        await db.refresh(message)
        return message

    stmt = (
        update(Message)
        .where(
            Message.msg_id == message.msg_id,
            Message.version == message.version,
        )
        .values(
            status=target_status.value,
            version=message.version + 1,
        )
    )
    result = await db.execute(stmt)

    if result.rowcount == 0:
        logger.warning(
            "optimistic_lock_conflict",
            trace_id=trace_id,
            msg_id=str(message.msg_id),
            expected_version=message.version,
        )
        await db.refresh(message)
        return message

    await db.commit()
    await db.refresh(message)

    logger.info(
        "status_transitioned",
        trace_id=trace_id,
        msg_id=str(message.msg_id),
        from_status=current.value,
        to_status=target_status.value,
        new_version=message.version,
    )
    return message


def _simulate_delivery(message: Message) -> None:
    pass
