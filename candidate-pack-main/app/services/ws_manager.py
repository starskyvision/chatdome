import asyncio
import json
import uuid
from collections import defaultdict

import structlog

logger = structlog.get_logger()


class ConnectionManager:
    def __init__(self):
        self._connections: dict[int, dict[str, asyncio.Queue]] = defaultdict(dict)

    def register(self, user_id: int, device_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self._connections[user_id][device_id] = queue
        logger.info(
            "ws_registered",
            user_id=user_id,
            device_id=device_id,
            total_devices=len(self._connections[user_id]),
        )
        return queue

    def unregister(self, user_id: int, device_id: str) -> None:
        if device_id in self._connections.get(user_id, {}):
            del self._connections[user_id][device_id]
            if not self._connections[user_id]:
                del self._connections[user_id]
        logger.info("ws_unregistered", user_id=user_id, device_id=device_id)

    async def broadcast_to_user(
        self, user_id: int, event_type: str, payload: dict
    ) -> None:
        trace_id = payload.get("trace_id", str(uuid.uuid4()))
        message = json.dumps({
            "type": event_type,
            "trace_id": trace_id,
            "data": payload,
        })

        devices = self._connections.get(user_id, {})
        for device_id, queue in devices.items():
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                logger.warning(
                    "ws_queue_full",
                    user_id=user_id,
                    device_id=device_id,
                    trace_id=trace_id,
                )

        if devices:
            logger.info(
                "ws_broadcast",
                user_id=user_id,
                event_type=event_type,
                device_count=len(devices),
                trace_id=trace_id,
            )


manager = ConnectionManager()
