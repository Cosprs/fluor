"""Payment gateway abstraction."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
import uuid


@dataclass
class PaymentResult:
    ok: bool
    transaction_id: str | None = None
    error: str | None = None


class PaymentGateway(ABC):
    @abstractmethod
    def charge(self, customer_id: str, amount: Decimal) -> PaymentResult: ...

    @abstractmethod
    def refund(self, transaction_id: str) -> PaymentResult: ...


class FakeGateway(PaymentGateway):
    """Deterministic gateway for tests and local runs."""

    def __init__(self, decline_over: Decimal = Decimal("10000")):
        self.decline_over = decline_over
        self.charges: dict[str, Decimal] = {}

    def charge(self, customer_id: str, amount: Decimal) -> PaymentResult:
        if amount > self.decline_over:
            return PaymentResult(False, error="declined: amount over limit")
        tx = uuid.uuid4().hex
        self.charges[tx] = amount
        return PaymentResult(True, transaction_id=tx)

    def refund(self, transaction_id: str) -> PaymentResult:
        if self.charges.pop(transaction_id, None) is None:
            return PaymentResult(False, error="unknown transaction")
        return PaymentResult(True, transaction_id=transaction_id)
