"""Checkout orchestration: cart -> priced order -> reserved stock -> payment."""
import logging
import uuid

from .cart import Cart, PricingEngine
from .inventory import InventoryRepository, OutOfStockError
from .models import Order, OrderStatus
from .notifications import NotificationService
from .payments import PaymentGateway

log = logging.getLogger(__name__)


class CheckoutError(Exception):
    pass


class CheckoutService:
    def __init__(
        self,
        inventory: InventoryRepository,
        gateway: PaymentGateway,
        pricing: PricingEngine,
        notifier: NotificationService,
    ):
        self.inventory = inventory
        self.gateway = gateway
        self.pricing = pricing
        self.notifier = notifier

    def checkout(self, cart: Cart, coupon: str | None = None) -> Order:
        if not cart.items():
            raise CheckoutError("cart is empty")
        order = Order(id=uuid.uuid4().hex[:12], customer=cart.customer, items=cart.items())
        self.pricing.apply(order, coupon)

        try:
            self.inventory.reserve(order.items)
        except OutOfStockError as e:
            raise CheckoutError(str(e)) from e

        result = self.gateway.charge(order.customer.id, order.total)
        if not result.ok:
            self.inventory.release(order.items)
            raise CheckoutError(result.error or "payment failed")

        order.status = OrderStatus.PAID
        self.notifier.order_confirmed(order)
        log.info("order %s paid (%s)", order.id, order.total)
        return order
