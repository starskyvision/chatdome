import json
import uuid
from datetime import datetime, timezone

import structlog
from redis.asyncio import Redis
from sqlalchemy import select, case, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.redis_client import redis_client
from app.models import Message, ConversationRead

logger = structlog.get_logger()

_CONVERSATIONS_PREFIX = "user:{user_id}:conversations"
_UNREAD_PREFIX = "user:{user_id}:conversation:{peer_id}:unread"
_CONVERSATION_DETAIL_PREFIX = "user:{user_id}:conversation:{peer_id}:detail"


def _conv_key(user_id: int) -> str:
    return _CONVERSATIONS_PREFIX.format(user_id=user_id)


def _unread_key(user_id: int, peer_id: int) -> str:
    return _UNREAD_PREFIX.format(user_id=user_id, peer_id=peer_id)


def _detail_key(user_id: int, peer_id: int) -> str:
    return _CONVERSATION_DETAIL_PREFIX.format(user_id=user_id, peer_id=peer_id)


async def update_conversation_on_send(
    redis: Redis,
    message: Message,
    trace_id: str,
) -> None:
    log = logger.bind(
        trace_id=trace_id,
        msg_id=str(message.msg_id),
        sender_id=message.sender_id,
        receiver_id=message.receiver_id,
        action="update_conversation_on_send",
    )

    now = datetime.now(timezone.utc).timestamp()
    detail = json.dumps({
        "last_msg_id": str(message.msg_id),
        "last_msg_content": message.content[:200],
        "last_msg_sender_id": message.sender_id,
        "last_msg_created_at": message.created_at.isoformat() if message.created_at else None,
    })

    pipe = redis.pipeline()

    pipe.zadd(_conv_key(message.sender_id), {str(message.receiver_id): now})
    pipe.set(_detail_key(message.sender_id, message.receiver_id), detail)

    pipe.zadd(_conv_key(message.receiver_id), {str(message.sender_id): now})
    pipe.set(_detail_key(message.receiver_id, message.sender_id), detail)
    pipe.incr(_unread_key(message.receiver_id, message.sender_id))

    await pipe.execute()

    log.info("conversation_updated", result="success")


async def mark_conversation_read(
    redis: Redis,
    user_id: int,
    peer_id: int,
    last_read_msg_id: str,
    device_id: str,
    trace_id: str,
) -> None:
    log = logger.bind(
        trace_id=trace_id,
        user_id=user_id,
        peer_id=peer_id,
        device_id=device_id,
        action="mark_conversation_read",
    )

    clear_key = f"cleared:{_unread_key(user_id, peer_id)}"
    was_cleared = await redis.set(clear_key, last_read_msg_id, nx=True, ex=86400)

    if was_cleared:
        await redis.set(_unread_key(user_id, peer_id), 0)
        log.info("unread_cleared", result="success", last_read_msg_id=last_read_msg_id)
    else:
        existing = await redis.get(clear_key)
        if existing == last_read_msg_id:
            log.info("already_cleared", result="idempotent", last_read_msg_id=last_read_msg_id)
        else:
            await redis.set(_unread_key(user_id, peer_id), 0)
            await redis.set(clear_key, last_read_msg_id, ex=86400)
            log.info("unread_cleared_updated", result="success", last_read_msg_id=last_read_msg_id)


async def mark_conversation_read_db(
    db: AsyncSession,
    user_id: int,
    peer_id: int,
    last_read_msg_id: str,
    trace_id: str,
) -> None:
    now = datetime.now(timezone.utc)

    msg_stmt = select(Message.created_at).where(Message.msg_id == last_read_msg_id)
    msg_result = await db.execute(msg_stmt)
    msg_row = msg_result.first()
    last_read_at = msg_row.created_at if msg_row else now

    existing_stmt = select(ConversationRead).where(
        ConversationRead.user_id == user_id,
        ConversationRead.peer_id == peer_id,
    )
    existing_result = await db.execute(existing_stmt)
    existing = existing_result.scalar_one_or_none()

    if existing:
        existing.last_read_msg_id = last_read_msg_id
        existing.last_read_at = last_read_at
    else:
        db.add(ConversationRead(
            user_id=user_id,
            peer_id=peer_id,
            last_read_msg_id=last_read_msg_id,
            last_read_at=last_read_at,
        ))

    await db.commit()
    logger.info("mark_read_db", trace_id=trace_id, user_id=user_id, peer_id=peer_id, last_read_msg_id=last_read_msg_id)


async def get_conversation_list_from_redis(
    redis: Redis,
    user_id: int,
    trace_id: str,
) -> list[dict]:
    conv_key = _conv_key(user_id)
    peer_ids = await redis.zrevrange(conv_key, 0, 49, withscores=True)

    if not peer_ids:
        return []

    results = []
    pipe = redis.pipeline()
    for peer_id_bytes, _ in peer_ids:
        peer_id = int(peer_id_bytes)
        pipe.get(_detail_key(user_id, peer_id))
        pipe.get(_unread_key(user_id, peer_id))

    raw_data = await pipe.execute()

    for i, (peer_id_bytes, score) in enumerate(peer_ids):
        peer_id = int(peer_id_bytes)
        detail_raw = raw_data[i * 2]
        unread_raw = raw_data[i * 2 + 1]

        if detail_raw:
            detail = json.loads(detail_raw)
        else:
            detail = {}

        results.append({
            "peer_id": peer_id,
            "last_msg_id": detail.get("last_msg_id"),
            "last_msg_content": detail.get("last_msg_content", ""),
            "last_msg_sender_id": detail.get("last_msg_sender_id"),
            "last_msg_created_at": detail.get("last_msg_created_at"),
            "unread_count": int(unread_raw) if unread_raw else 0,
        })

    logger.info("conversation_list_fetched_from_redis", trace_id=trace_id, user_id=user_id, count=len(results))
    return results


async def get_conversation_list_from_db(
    db: AsyncSession,
    user_id: int,
    trace_id: str,
) -> list[dict]:
    peer_expr = case(
        (Message.sender_id == user_id, Message.receiver_id),
        else_=Message.sender_id,
    ).label("peer_id")

    stmt = (
        select(
            Message.msg_id,
            Message.sender_id,
            Message.receiver_id,
            Message.content,
            Message.created_at,
            peer_expr,
        )
        .where(
            (Message.sender_id == user_id) | (Message.receiver_id == user_id),
            Message.status == "success",
        )
        .order_by(Message.created_at.desc())
    )

    result = await db.execute(stmt)
    rows = result.all()

    read_stmt = select(
        ConversationRead.peer_id,
        ConversationRead.last_read_at,
    ).where(ConversationRead.user_id == user_id)
    read_result = await db.execute(read_stmt)
    read_map = {row.peer_id: row.last_read_at for row in read_result.all()}

    seen_peers = set()
    results = []
    for row in rows:
        peer_id = row.peer_id
        if peer_id in seen_peers:
            continue
        seen_peers.add(peer_id)

        last_read_at = read_map.get(peer_id)
        if last_read_at:
            unread_stmt = select(func.count()).select_from(Message).where(
                Message.sender_id == peer_id,
                Message.receiver_id == user_id,
                Message.status == "success",
                Message.created_at > last_read_at,
            )
            unread_result = await db.execute(unread_stmt)
            unread_count = unread_result.scalar() or 0
        else:
            unread_stmt = select(func.count()).select_from(Message).where(
                Message.sender_id == peer_id,
                Message.receiver_id == user_id,
                Message.status == "success",
            )
            unread_result = await db.execute(unread_stmt)
            unread_count = unread_result.scalar() or 0

        results.append({
            "peer_id": peer_id,
            "last_msg_id": str(row.msg_id),
            "last_msg_content": row.content[:200] if row.content else "",
            "last_msg_sender_id": row.sender_id,
            "last_msg_created_at": row.created_at.isoformat() if row.created_at else None,
            "unread_count": unread_count,
        })

        if len(results) >= 50:
            break

    logger.info("conversation_list_fetched_from_db", trace_id=trace_id, user_id=user_id, count=len(results))
    return results


async def get_conversation_list(
    redis: Redis,
    user_id: int,
    trace_id: str,
    db: AsyncSession | None = None,
) -> list[dict]:
    try:
        result = await get_conversation_list_from_redis(redis, user_id, trace_id)
        if result:
            return result
    except Exception:
        logger.warning("redis_conversation_list_failed", trace_id=trace_id, user_id=user_id)

    if db is not None:
        return await get_conversation_list_from_db(db, user_id, trace_id)

    return []
