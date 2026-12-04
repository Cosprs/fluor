"""Shopping cart and pricing rules."""
from decimal import Decimal

from .models import Customer, LineItem, Order, Product


class Cart:
    def __init__(self, customer: Customer):
        self.customer = customer
        self._items: dict[str, LineItem] = {}

    def add(self, product: Product, qty: int = 1) -> None:
        if qty <= 0:
            raise ValueError("quantity must be positive")
        item = self._items.get(product.sku)
        if item:
            item.quantity += qty
        else:
            self._items[product.sku] = LineItem(product, qty)

    def remove(self, sku: str) -> None:
        self._items.pop(sku, None)

    def items(self) -> list[LineItem]:
        return list(self._items.values())


class PricingEngine:
    """Applies promotions and loyalty discounts to an order."""

    LOYALTY_RATE = Decimal("0.01")  # 1 cent per point

    def __init__(self, coupons: dict[str, Decimal] | None = None):
        self.coupons = coupons or {}

    def apply(self, order: Order, coupon: str | None = None) -> Order:
        discount = Decimal("0")
        if coupon and coupon in self.coupons:
            discount += self.coupons[coupon]
        discount += order.customer.loyalty_points * self.LOYALTY_RATE
        order.discount = discount
        return order
