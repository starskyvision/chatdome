import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    String,
    Text,
    DateTime,
    Index,
    BigInteger,
    Integer,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class MessageStatus(str, enum.Enum):
    PENDING = "pending"
    SENDING = "sending"
    SUCCESS = "success"
    FAILED = "failed"
    REVOKED = "revoked"

    @classmethod
    def allowed_transitions(cls) -> dict["MessageStatus", set["MessageStatus"]]:
        return {
            cls.PENDING: {cls.SENDING, cls.REVOKED},
            cls.SENDING: {cls.SUCCESS, cls.FAILED},
            cls.FAILED: {cls.SENDING},
        }

    def can_transition_to(self, target: "MessageStatus") -> bool:
        return target in self.allowed_transitions().get(self, set())


def _utcnow():
    return datetime.now(timezone.utc)


class Message(Base):
    __tablename__ = "messages"

    msg_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    client_msg_id: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    sender_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    receiver_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=MessageStatus.PENDING.value
    )
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
    )

    __table_args__ = (
        Index(
            "ix_messages_receiver_sender_created",
            "receiver_id",
            "sender_id",
            "created_at",
        ),
    )

    def __repr__(self):
        return (
            f"<Message msg_id={self.msg_id} "
            f"client_msg_id={self.client_msg_id} "
            f"sender={self.sender_id} receiver={self.receiver_id} "
            f"status={self.status} version={self.version}>"
        )


class ConversationRead(Base):
    __tablename__ = "conversation_reads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    peer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_read_msg_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    last_read_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
    )

    __table_args__ = (
        UniqueConstraint("user_id", "peer_id", name="uq_conv_read_user_peer"),
        Index("ix_conv_read_user", "user_id"),
    )
