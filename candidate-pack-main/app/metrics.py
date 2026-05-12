from prometheus_client import Counter, Histogram

MESSAGE_SEND_TOTAL = Counter(
    "message_send_total",
    "Total number of message send attempts",
    ["result"],
)

MESSAGE_SEND_DURATION = Histogram(
    "message_send_duration_seconds",
    "Duration of message send operation",
    buckets=[0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0],
)

STATUS_TRANSITION_TOTAL = Counter(
    "message_status_transition_total",
    "Total number of message status transitions",
    ["from_status", "to_status"],
)

UNREAD_UPDATE_TOTAL = Counter(
    "unread_update_total",
    "Total number of unread count updates",
    ["action"],
)

SYNC_REQUEST_TOTAL = Counter(
    "sync_request_total",
    "Total number of sync requests",
    ["result"],
)
