"""Customer notifications."""
from .models import Order


class EmailTemplate:
    CONFIRMED = "Hi {name}, your order {order_id} ({total}) is confirmed."
    SHIPPED = "Hi {name}, order {order_id} is on its way."

    @staticmethod
    def render(template: str, order: Order) -> str:
        return template.format(name=order.customer.name, order_id=order.id, total=order.total)


class NotificationService:
    def __init__(self, sender=print):
        self.sender = sender
        self.sent: list[tuple[str, str]] = []

    def order_confirmed(self, order: Order) -> None:
        self._send(order.customer.email, EmailTemplate.render(EmailTemplate.CONFIRMED, order))

    def order_shipped(self, order: Order) -> None:
        self._send(order.customer.email, EmailTemplate.render(EmailTemplate.SHIPPED, order))

    def _send(self, to: str, body: str) -> None:
        self.sent.append((to, body))
        self.sender(f"[mail to {to}] {body}")
