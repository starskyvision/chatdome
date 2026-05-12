from datetime import datetime

from pydantic import BaseModel, Field


class SendMessageRequest(BaseModel):
    client_msg_id: str = Field(..., min_length=1, max_length=64)
    sender_id: int = Field(..., gt=0)
    receiver_id: int = Field(..., gt=0)
    content: str = Field(..., min_length=1, max_length=4096)
    device_id: str = Field(..., min_length=1, max_length=64)


class MessageResponse(BaseModel):
    msg_id: str
    client_msg_id: str
    sender_id: int
    receiver_id: int
    content: str
    status: str
    version: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SyncMessagesRequest(BaseModel):
    user_id: int = Field(..., gt=0)
    device_id: str = Field(..., min_length=1, max_length=64)
    last_sync_timestamp: datetime


class SyncMessagesResponse(BaseModel):
    messages: list[MessageResponse]
    has_more: bool = False


class MarkReadRequest(BaseModel):
    user_id: int = Field(..., gt=0)
    peer_id: int = Field(..., gt=0)
    device_id: str = Field(..., min_length=1, max_length=64)
    last_read_msg_id: str


class ConversationItem(BaseModel):
    peer_id: int
    last_msg_id: str | None = None
    last_msg_content: str = ""
    last_msg_sender_id: int | None = None
    last_msg_created_at: datetime | None = None
    unread_count: int = 0


class ConversationListResponse(BaseModel):
    conversations: list[ConversationItem]
