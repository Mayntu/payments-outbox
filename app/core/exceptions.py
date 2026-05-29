class PaymentNotFoundError(Exception):
    def __init__(self, payment_id: str) -> None:
        super().__init__(f"Payment {payment_id} not found")
        self.payment_id = payment_id


class DuplicatePaymentError(Exception):
    """Raised by repository when idempotency_key unique constraint is violated."""
    def __init__(self, idempotency_key: str) -> None:
        super().__init__(f"Payment with idempotency key {idempotency_key} already exists")
        self.idempotency_key = idempotency_key


class WebhookDeliveryError(Exception):
    def __init__(self, url: str, attempts: int) -> None:
        super().__init__(f"Webhook delivery to {url} failed after {attempts} attempts")
        self.url = url
        self.attempts = attempts
