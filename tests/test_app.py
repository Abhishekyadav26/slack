import hashlib
import hmac
import time

from fastapi.testclient import TestClient

from app.main import app
from app.slack import SlackRequestError, format_conversation_for_llm, verify_slack_signature


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_format_conversation_for_llm_includes_message_details() -> None:
    messages = [
        {"ts": "123.456", "user": "U123", "text": "Ship it"},
        {"ts": "123.789", "bot_id": "B456", "text": "Deployed"},
    ]

    transcript = format_conversation_for_llm(messages, 1000)

    assert "123.456 U123: Ship it" in transcript
    assert "123.789 B456: Deployed" in transcript


def test_verify_slack_signature_accepts_valid_request() -> None:
    body = b"payload=test"
    timestamp = str(int(time.time()))
    secret = "test-secret"
    base_string = f"v0:{timestamp}:{body.decode('utf-8')}"
    digest = hmac.new(secret.encode(), base_string.encode(), hashlib.sha256).hexdigest()

    verify_slack_signature(
        raw_body=body,
        timestamp=timestamp,
        signature=f"v0={digest}",
        signing_secret=secret,
    )


def test_verify_slack_signature_rejects_invalid_signature() -> None:
    try:
        verify_slack_signature(
            raw_body=b"payload=test",
            timestamp=str(int(time.time())),
            signature="v0=invalid",
            signing_secret="test-secret",
        )
    except SlackRequestError as exc:
        assert str(exc) == "Slack signature mismatch"
    else:
        raise AssertionError("Expected SlackRequestError")
