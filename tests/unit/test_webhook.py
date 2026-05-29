from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.core.exceptions import WebhookDeliveryError
from app.worker.webhook import send_webhook

_URL = "https://example.com/hook"
_PAYLOAD = {"payment_id": "abc", "status": "succeeded"}


def _mock_client(status_code: int = 200) -> httpx.AsyncClient:
    response = MagicMock(spec=httpx.Response)
    response.status_code = status_code
    response.is_success = status_code < 400
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post = AsyncMock(return_value=response)
    return client


async def test_send_webhook_success_first_attempt() -> None:
    client = _mock_client(200)
    await send_webhook(_URL, _PAYLOAD, client=client)
    client.post.assert_called_once()


async def test_send_webhook_retries_on_non_2xx_then_succeeds() -> None:
    response_fail = MagicMock(spec=httpx.Response)
    response_fail.status_code = 503
    response_fail.is_success = False

    response_ok = MagicMock(spec=httpx.Response)
    response_ok.status_code = 200
    response_ok.is_success = True

    client = AsyncMock(spec=httpx.AsyncClient)
    client.post = AsyncMock(side_effect=[response_fail, response_ok])

    with patch("asyncio.sleep", new=AsyncMock()):
        await send_webhook(_URL, _PAYLOAD, client=client)

    assert client.post.call_count == 2


async def test_send_webhook_raises_after_max_attempts() -> None:
    client = _mock_client(500)
    client.post.return_value.is_success = False

    with patch("asyncio.sleep", new=AsyncMock()):
        with pytest.raises(WebhookDeliveryError) as exc_info:
            await send_webhook(_URL, _PAYLOAD, max_attempts=3, client=client)

    assert exc_info.value.url == _URL
    assert exc_info.value.attempts == 3
    assert client.post.call_count == 3


async def test_send_webhook_retries_on_http_error() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post = AsyncMock(side_effect=httpx.ConnectError("connection refused"))

    with patch("asyncio.sleep", new=AsyncMock()):
        with pytest.raises(WebhookDeliveryError):
            await send_webhook(_URL, _PAYLOAD, max_attempts=2, client=client)

    assert client.post.call_count == 2
