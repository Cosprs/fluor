"""Shipping quotes and dispatch."""
from decimal import Decimal

from .models import Order, OrderStatus
from .notifications import NotificationService


class ShippingCalculator:
    BASE = Decimal("4.90")
    PER_KG = Decimal("1.20")
    FREE_OVER = Decimal("75")

    def quote(self, order: Order) -> Decimal:
        if order.total >= self.FREE_OVER:
            return Decimal("0")
        kg = sum(i.product.weight_kg * i.quantity for i in order.items)
        return self.BASE + self.PER_KG * Decimal(str(round(kg, 2)))


class Dispatcher:
    def __init__(self, notifier: NotificationService):
        self.notifier = notifier

    def ship(self, order: Order) -> None:
        if order.status is not OrderStatus.PAID:
            raise ValueError(f"order {order.id} is {order.status.value}, not paid")
        order.status = OrderStatus.SHIPPED
        self.notifier.order_shipped(order)
