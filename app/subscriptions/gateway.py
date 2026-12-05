"""Adapter درگاه پرداخت. هیچ درگاه ساختگی وجود ندارد.
برای اتصال واقعی: یک کلاس جدید از PaymentGateway بسازید (مثلاً ZarinpalGateway)،
در GATEWAYS ثبت کنید و PAYMENT_PROVIDER را در Environment تنظیم کنید.
کلیدهای درگاه (merchant id و ...) فقط از Environment خوانده شوند."""
from abc import ABC, abstractmethod


class GatewayNotConfigured(Exception):
    pass


class PaymentGateway(ABC):
    name = "base"

    @abstractmethod
    def create_payment(self, payment, callback_url: str) -> str:
        """پرداخت را نزد درگاه ثبت می‌کند و آدرس ریدایرکت کاربر را برمی‌گرداند (و provider_ref را ست می‌کند)."""

    @abstractmethod
    def verify(self, params: dict) -> tuple[str, bool]:
        """پارامترهای بازگشتی از درگاه را راستی‌آزمایی می‌کند: (provider_ref, paid)."""


class NullGateway(PaymentGateway):
    name = "none"

    def create_payment(self, payment, callback_url):
        raise GatewayNotConfigured()

    def verify(self, params):
        raise GatewayNotConfigured()


GATEWAYS: dict[str, type[PaymentGateway]] = {"none": NullGateway}


def get_gateway(name: str) -> PaymentGateway:
    return GATEWAYS.get(name, NullGateway)()
