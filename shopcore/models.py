"""Domain models for the shopcore order service."""
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum


class OrderStatus(Enum):
    PENDING = "pending"
    PAID = "paid"
    SHIPPED = "shipped"
    CANCELLED = "cancelled"


@dataclass
class Customer:
    id: str
    email: str
    name: str
    loyalty_points: int = 0


@dataclass
class Product:
    sku: str
    name: str
    price: Decimal
    weight_kg: float = 0.0


@dataclass
class LineItem:
    product: Product
    quantity: int

    @property
    def subtotal(self) -> Decimal:
        return self.product.price * self.quantity


@dataclass
class Order:
    id: str
    customer: Customer
    items: list[LineItem] = field(default_factory=list)
    status: OrderStatus = OrderStatus.PENDING
    discount: Decimal = Decimal("0")

    @property
    def total(self) -> Decimal:
        gross = sum((i.subtotal for i in self.items), Decimal("0"))
        return max(gross - self.discount, Decimal("0"))
