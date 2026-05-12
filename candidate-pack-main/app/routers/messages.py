import asyncio
import uuid
from datetime import datetime

import structlog
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.redis_client import redis_client
from app.schemas import (
    SendMessageRequest,
    MessageResponse,
    SyncMessagesRequest,
    SyncMessagesResponse,
    MarkReadRequest,
    ConversationListResponse,
    ConversationItem,
)
from app.services.message_service import send_message
from app.services.conversation_service import (
    update_conversation_on_send,
    mark_conversation_read,
    mark_conversation_read_db,
    get_conversation_list,
)
from app.services.sync_service import sync_messages, get_chat_history
from app.services.ws_manager import manager
from app.metrics import MESSAGE_SEND_TOTAL, MESSAGE_SEND_DURATION, UNREAD_UPDATE_TOTAL

router = APIRouter()
logger = structlog.get_logger()


@router.post("/messages/send", response_model=MessageResponse)
async def api_send_message(
    req: SendMessageRequest,
    db: AsyncSession = Depends(get_db),
):
    with MESSAGE_SEND_DURATION.time():
        message = await send_message(db, req)

    if message.status == "success":
        MESSAGE_SEND_TOTAL.labels(result="success").inc()
        try:
            await update_conversation_on_send(redis_client, message, message.trace_id)
        except Exception:
            logger.warning("redis_update_failed", msg_id=message.msg_id)

        await manager.broadcast_to_user(
            message.receiver_id,
            "new_message",
            {
                "trace_id": message.trace_id,
                "msg_id": str(message.msg_id),
                "sender_id": message.sender_id,
                "content": message.content[:100],
            },
        )
        await manager.broadcast_to_user(
            message.sender_id,
            "message_status_changed",
            {
                "trace_id": message.trace_id,
                "msg_id": str(message.msg_id),
                "client_msg_id": message.client_msg_id,
                "status": message.status,
            },
        )
    else:
        MESSAGE_SEND_TOTAL.labels(result="failed").inc()

    return MessageResponse.model_validate(message)


@router.post("/messages/sync", response_model=SyncMessagesResponse)
async def api_sync_messages(
    req: SyncMessagesRequest,
    db: AsyncSession = Depends(get_db),
):
    return await sync_messages(db, req)


@router.get("/messages/history/{user_id}/{peer_id}", response_model=list[MessageResponse])
async def api_get_chat_history(
    user_id: int,
    peer_id: int,
    before: str | None = None,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
):
    return await get_chat_history(db, user_id, peer_id, before, limit)


@router.post("/conversations/mark_read")
async def api_mark_read(req: MarkReadRequest, db: AsyncSession = Depends(get_db)):
    trace_id = str(uuid.uuid4())
    try:
        await mark_conversation_read(
            redis_client,
            req.user_id,
            req.peer_id,
            str(req.last_read_msg_id),
            req.device_id,
            trace_id,
        )
        UNREAD_UPDATE_TOTAL.labels(action="clear").inc()
    except Exception:
        logger.warning("redis_mark_read_failed", user_id=req.user_id, peer_id=req.peer_id)

    try:
        await mark_conversation_read_db(
            db,
            req.user_id,
            req.peer_id,
            str(req.last_read_msg_id),
            trace_id,
        )
    except Exception as e:
        logger.warning("db_mark_read_failed", user_id=req.user_id, peer_id=req.peer_id, error=str(e))

    await manager.broadcast_to_user(
        req.user_id,
        "unread_cleared",
        {
            "trace_id": trace_id,
            "peer_id": req.peer_id,
            "last_read_msg_id": str(req.last_read_msg_id),
        },
    )
    return {"result": "ok"}


@router.get("/conversations/{user_id}", response_model=ConversationListResponse)
async def api_get_conversations(user_id: int, db: AsyncSession = Depends(get_db)):
    trace_id = str(uuid.uuid4())
    try:
        items = await get_conversation_list(redis_client, user_id, trace_id, db=db)
    except Exception as e:
        logger.error("conversation_list_error", trace_id=trace_id, user_id=user_id, error=str(e))
        items = []
    conversations = [
        ConversationItem(
            peer_id=item["peer_id"],
            last_msg_id=item.get("last_msg_id"),
            last_msg_content=item.get("last_msg_content", ""),
            last_msg_sender_id=item.get("last_msg_sender_id"),
            last_msg_created_at=datetime.fromisoformat(item["last_msg_created_at"]) if item.get("last_msg_created_at") else None,
            unread_count=item.get("unread_count", 0),
        )
        for item in items
    ]
    return ConversationListResponse(conversations=conversations)


@router.websocket("/ws/{user_id}/{device_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: int, device_id: str):
    await websocket.accept()
    queue = manager.register(user_id, device_id)
    try:
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=30)
                await websocket.send_text(message)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "ping"})
    except WebSocketDisconnect:
        manager.unregister(user_id, device_id)
    except Exception:
        manager.unregister(user_id, device_id)
