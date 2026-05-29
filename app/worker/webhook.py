import asyncio
from typing import Any

import httpx
import structlog

from app.core.exceptions import WebhookDeliveryError

logger = structlog.get_logger(__name__)


async def send_webhook(
    webhook_url: str,
    payload: dict[str, Any],
    *,
    max_attempts: int = 3,
    client: httpx.AsyncClient | None = None,
) -> None:
    _client = client or httpx.AsyncClient(timeout=10.0)
    _owns_client = client is None

    try:
        for attempt in range(max_attempts):
            try:
                log = logger.bind(url=webhook_url, attempt=attempt + 1)
                response = await _client.post(webhook_url, json=payload)
                if response.is_success:
                    log.info("webhook.delivered", status_code=response.status_code)
                    return
                log.warning("webhook.non_2xx", status_code=response.status_code)
            except httpx.HTTPError as exc:
                logger.bind(url=webhook_url, attempt=attempt + 1).warning(
                    "webhook.http_error", error=str(exc)
                )

            if attempt < max_attempts - 1:
                backoff = 2**attempt
                await asyncio.sleep(backoff)

        raise WebhookDeliveryError(webhook_url, max_attempts)
    finally:
        if _owns_client:
            await _client.aclose()
