import urllib.request
import json


def test_health():
    resp = urllib.request.urlopen("http://localhost:8000/health")
    result = json.loads(resp.read())
    print("=== Health Check ===")
    print(result)
    assert result["status"] == "ok"
    print("PASS\n")


def test_send_message():
    data = json.dumps({
        "client_msg_id": "test-msg-001",
        "sender_id": 1001,
        "receiver_id": 1002,
        "content": "Hello, this is a test message!",
        "device_id": "device-iphone-13",
    }).encode()
    req = urllib.request.Request(
        "http://localhost:8000/api/v1/messages/send",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    resp = urllib.request.urlopen(req)
    result = json.loads(resp.read())
    print("=== Send Message ===")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    assert result["status"] == "success"
    assert result["sender_id"] == 1001
    assert result["receiver_id"] == 1002
    print("PASS\n")
    return result


def test_idempotent_send(first_result):
    data = json.dumps({
        "client_msg_id": "test-msg-001",
        "sender_id": 1001,
        "receiver_id": 1002,
        "content": "Hello, this is a test message!",
        "device_id": "device-iphone-13",
    }).encode()
    req = urllib.request.Request(
        "http://localhost:8000/api/v1/messages/send",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    resp = urllib.request.urlopen(req)
    result = json.loads(resp.read())
    print("=== Duplicate Send (Idempotent) ===")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    assert result["msg_id"] == first_result["msg_id"]
    print(f"Same msg_id confirmed: {result['msg_id']}")
    print("PASS\n")


def test_send_second_message():
    data = json.dumps({
        "client_msg_id": "test-msg-002",
        "sender_id": 1002,
        "receiver_id": 1001,
        "content": "Hi! Reply from 1002.",
        "device_id": "device-android-8",
    }).encode()
    req = urllib.request.Request(
        "http://localhost:8000/api/v1/messages/send",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    resp = urllib.request.urlopen(req)
    result = json.loads(resp.read())
    print("=== Send Second Message ===")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    assert result["status"] == "success"
    print("PASS\n")


def test_chat_history():
    resp = urllib.request.urlopen("http://localhost:8000/api/v1/messages/history/1001/1002")
    result = json.loads(resp.read())
    print("=== Chat History ===")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    assert len(result) >= 2
    print("PASS\n")


if __name__ == "__main__":
    test_health()
    first = test_send_message()
    test_idempotent_send(first)
    test_send_second_message()
    test_chat_history()
    print("All tests passed!")
