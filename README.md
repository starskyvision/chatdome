# 一对一私聊消息系统

一个可靠、一致、高性能的一对一私聊消息后端系统，基于 FastAPI 构建。针对消息去重、状态回滚、多设备不一致等核心问题提供了完整解决方案。

## 核心特性

- **消息幂等发送** — 客户端生成 `client_msg_id`，服务端基于唯一索引实现天然去重，重复发送返回已有消息
- **消息状态机** — `pending → sending → success/failed` 严格状态流转，非法转换被拒绝
- **乐观锁并发控制** — 基于 `version` 字段的乐观锁，防止状态回滚和并发冲突
- **多设备实时推送** — WebSocket 支持同一用户多设备同时在线，消息实时广播
- **会话列表与未读计数** — Redis 缓存 + 数据库双写，Redis 不可用时自动回退到数据库查询
- **未读消息红点** — 精确的未读计数，基于已读时间戳计算，支持部分标记已读
- **消息同步** — 支持按时间戳增量同步，适配多设备离线后上线场景
- **可观测性** — 结构化日志（trace_id 串联）、Prometheus 指标、请求耗时追踪

## 技术栈

| 组件 | 技术 |
|------|------|
| Web 框架 | FastAPI + Uvicorn |
| ORM | SQLAlchemy 2.0 (async) |
| 数据库 | SQLite（默认）/ PostgreSQL |
| 缓存 | Redis（可选，不可用时自动降级） |
| 实时通信 | WebSocket |
| 日志 | structlog（JSON 格式） |
| 监控 | Prometheus Client |
| 数据校验 | Pydantic v2 |

## 项目结构

```
app/
├── main.py                      # 应用入口、生命周期管理、静态文件
├── config.py                    # 配置管理（环境变量 / .env）
├── database.py                  # 异步数据库引擎与会话工厂
├── models.py                    # SQLAlchemy 模型（Message, ConversationRead）
├── schemas.py                   # Pydantic 请求/响应模型
├── redis_client.py              # Redis 异步客户端
├── metrics.py                   # Prometheus 指标定义
├── middleware.py                 # TraceID 追踪中间件
├── routers/
│   └── messages.py              # API 路由（消息、会话、WebSocket）
├── services/
│   ├── message_service.py       # 消息发送、状态流转、乐观锁
│   ├── conversation_service.py  # 会话列表、未读计数、已读标记
│   ├── sync_service.py          # 消息同步、聊天历史
│   └── ws_manager.py            # WebSocket 连接管理器
└── static/
    └── index.html               # Web 聊天界面
```

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

如需 SQLite 支持（默认）：

```bash
pip install aiosqlite
```

如需 PostgreSQL 支持：

```bash
pip install asyncpg
```

### 2. 配置环境

复制示例配置文件并按需修改：

```bash
cp .env.example .env
```

`.env` 配置项：

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `DATABASE_URL` | `sqlite+aiosqlite:///./chat.db` | 数据库连接字符串 |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis 连接地址 |
| `LOG_LEVEL` | `INFO` | 日志级别 |

> SQLite 模式无需额外安装数据库，开箱即用。Redis 为可选组件，未运行时系统自动降级到数据库查询。

### 3. 启动服务

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

启动后访问：
- 聊天界面：http://localhost:8000/
- API 文档：http://localhost:8000/docs
- 健康检查：http://localhost:8000/health
- Prometheus 指标：http://localhost:8000/metrics

## API 接口

### 发送消息

```
POST /api/v1/messages/send
```

```json
{
  "client_msg_id": "client-1001-1700000000-1",
  "sender_id": 1001,
  "receiver_id": 1002,
  "content": "你好",
  "device_id": "device-web"
}
```

- `client_msg_id` 由客户端生成（UUID），服务端基于此字段去重
- 重复的 `client_msg_id` 直接返回已有消息，不会重复入库

### 获取会话列表

```
GET /api/v1/conversations/{user_id}
```

返回按最新消息时间排序的会话列表，包含未读计数：

```json
{
  "conversations": [
    {
      "peer_id": 1002,
      "last_msg_id": "uuid-xxx",
      "last_msg_content": "你好",
      "last_msg_sender_id": 1002,
      "last_msg_created_at": "2026-05-12T10:30:00+00:00",
      "unread_count": 3
    }
  ]
}
```

### 标记已读

```
POST /api/v1/conversations/mark_read
```

```json
{
  "user_id": 1001,
  "peer_id": 1002,
  "device_id": "device-web",
  "last_read_msg_id": "uuid-xxx"
}
```

- 同时写入 Redis 和数据库，确保已读状态持久化
- 支持部分标记已读（只标记到某条消息，之后的仍为未读）

### 获取聊天历史

```
GET /api/v1/messages/history/{user_id}/{peer_id}?before={msg_id}&limit=50
```

### 消息同步（多设备）

```
POST /api/v1/messages/sync
```

```json
{
  "user_id": 1001,
  "device_id": "device-iphone",
  "last_sync_timestamp": "2026-05-12T00:00:00+00:00"
}
```

返回该时间戳之后的所有消息，支持分页。

### WebSocket 实时推送

```
WS /api/v1/ws/{user_id}/{device_id}
```

推送事件类型：

| 事件 | 说明 |
|------|------|
| `new_message` | 收到新消息 |
| `message_status_changed` | 消息状态变更（如发送成功） |
| `unread_cleared` | 未读数被清除 |
| `ping` | 心跳保活 |

## 架构设计

### 消息幂等性

```
客户端生成 client_msg_id (UUID)
        │
        ▼
服务端查询 client_msg_id 是否已存在
    ├── 存在 → 直接返回已有消息（幂等）
    └── 不存在 → 创建新消息 → 状态流转 → 返回
```

`client_msg_id` 字段设有数据库唯一索引，即使并发请求也无法插入重复记录。

### 消息状态机

```
  pending ──→ sending ──→ success
    │            │
    │            └──→ failed ──→ sending (重试)
    │
    └──→ revoked
```

状态转换通过 `_transition_status()` 函数执行，结合乐观锁确保并发安全：

```python
UPDATE messages
SET status = :target, version = version + 1
WHERE msg_id = :id AND version = :expected_version
```

若 `version` 不匹配（被其他请求修改），更新行数为 0，乐观锁生效。

### 会话列表双写策略

```
发送消息时：
    ├── Redis: ZADD 更新会话排序 + SET 更新会话详情 + INCR 未读计数
    └── DB: 消息入库（会话列表从消息表聚合查询）

查询会话列表时：
    ├── 优先从 Redis 读取（高性能）
    └── Redis 不可用 → 自动回退到数据库查询
```

### 未读计数机制

```
标记已读时：
    ├── Redis: SET unread_count = 0
    └── DB: UPSERT conversation_reads 记录 (user_id, peer_id, last_read_at)

查询未读数时（数据库回退）：
    ├── 有已读记录 → COUNT(messages WHERE created_at > last_read_at)
    └── 无已读记录 → COUNT(所有来自对方的消息)
```

### WebSocket 多设备管理

每个用户可同时连接多个设备，`ConnectionManager` 维护 `user_id → {device_id → Queue}` 映射。消息广播时遍历该用户所有设备的 Queue 投递。

## 数据模型

### messages 表

| 字段 | 类型 | 说明 |
|------|------|------|
| msg_id | VARCHAR(36) PK | 服务端消息 ID（UUID） |
| client_msg_id | VARCHAR(64) UQ | 客户端消息 ID（幂等键） |
| sender_id | BIGINT | 发送者 ID |
| receiver_id | BIGINT | 接收者 ID |
| content | TEXT | 消息内容 |
| status | VARCHAR(16) | 消息状态 |
| version | BIGINT | 乐观锁版本号 |
| trace_id | VARCHAR(64) | 追踪 ID |
| created_at | DATETIME | 创建时间 |
| updated_at | DATETIME | 更新时间 |

### conversation_reads 表

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER PK | 自增主键 |
| user_id | BIGINT | 用户 ID |
| peer_id | BIGINT | 对话对象 ID |
| last_read_msg_id | VARCHAR(36) | 最后已读消息 ID |
| last_read_at | DATETIME | 最后已读时间 |

## 可观测性

### 结构化日志

所有日志输出 JSON 格式，包含 `trace_id` 可串联请求链路：

```json
{
  "trace_id": "abc-123",
  "user_id": 1001,
  "event": "conversation_list_fetched_from_db",
  "count": 5,
  "level": "info",
  "timestamp": "2026-05-12T10:30:00Z"
}
```

### Prometheus 指标

| 指标 | 类型 | 标签 | 说明 |
|------|------|------|------|
| `message_send_total` | Counter | `result` | 消息发送计数 |
| `message_send_duration_seconds` | Histogram | - | 消息发送耗时 |
| `message_status_transition_total` | Counter | `from_status`, `to_status` | 状态转换计数 |
| `unread_update_total` | Counter | `action` | 未读更新计数 |
| `sync_request_total` | Counter | `result` | 同步请求计数 |

## Web 聊天界面

内置 Web 聊天界面，访问 http://localhost:8000/ 即可使用：

- 输入用户 ID 和设备 ID 登录
- 左侧会话列表显示所有对话，未读消息显示红点和数量
- 点击会话查看聊天历史，自动标记已读
- 底部输入框可发起新对话
- WebSocket 实时接收新消息

## 生产环境建议

1. **数据库**：将 `DATABASE_URL` 切换为 PostgreSQL，性能和并发能力更强
2. **Redis**：生产环境建议部署 Redis 集群，会话列表查询性能显著提升
3. **消息投递**：当前 `_simulate_delivery()` 为空实现，生产环境应接入实际推送服务（如 FCM、APNs）
4. **水平扩展**：WebSocket 管理器当前为进程内实现，多实例部署需替换为 Redis Pub/Sub 方案
5. **安全**：添加认证中间件，校验用户身份和设备合法性
