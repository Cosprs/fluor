"""Stock levels and reservations."""
from threading import Lock

from .models import LineItem


class OutOfStockError(Exception):
    def __init__(self, sku: str, requested: int, available: int):
        super().__init__(f"{sku}: requested {requested}, available {available}")
        self.sku = sku


class InventoryRepository:
    """In-memory stock store. Swap for a DB-backed version in production."""

    def __init__(self, stock: dict[str, int] | None = None):
        self._stock = dict(stock or {})
        self._lock = Lock()

    def available(self, sku: str) -> int:
        return self._stock.get(sku, 0)

    def reserve(self, items: list[LineItem]) -> None:
        with self._lock:
            for item in items:
                have = self.available(item.product.sku)
                if have < item.quantity:
                    raise OutOfStockError(item.product.sku, item.quantity, have)
            for item in items:
                self._stock[item.product.sku] -= item.quantity

    def release(self, items: list[LineItem]) -> None:
        with self._lock:
            for item in items:
                self._stock[item.product.sku] = self.available(item.product.sku) + item.quantity
