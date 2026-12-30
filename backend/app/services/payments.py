"""Paid courses: taking the buyer's payment and paying the author (docs/MARKETPLACE.md §8).

Recallable never holds card data or the author's money. With PAYMENTS_PROVIDER=stripe:

    author  → "Set up payments" → their own Stripe account (Connect Express), onboarded on
              Stripe's pages; `users.payout_ready` once Stripe says it can take payments
    buyer   → "Buy" → a MarketplaceOrder (PENDING) and a Stripe Checkout page; the charge goes
              to the author's account minus PLATFORM_FEE_PERCENT
    Stripe  → webhook → the order becomes PAID and only then is access given

Access is never given from the browser's return to the site: only the signed webhook counts.
With PAYMENTS_PROVIDER=none (the default) every course is free and a price can't be set.
"""

import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Protocol

import httpx
from sqlalchemy import ColumnElement, and_, func, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ConflictError, InvalidRequestError, NotFoundError
from app.db.types import utc_now
from app.models.marketplace import (
    MarketplaceAcquisition,
    MarketplaceDiscount,
    MarketplaceListing,
    MarketplaceOrder,
)
from app.models.user import User
from app.schemas.marketplace import (
    DiscountCreate,
    DiscountQuote,
    DiscountRead,
    PayoutStatus,
    Sale,
    Sales,
)
from app.services import notifications

PENDING, PAID, EXPIRED, REFUNDED = "PENDING", "PAID", "EXPIRED", "REFUNDED"
SIGNATURE_TOLERANCE = 300
MAX_DISCOUNTS = 20
# How long a payment page stays open (the provider allows from 30 minutes to 24 hours). While it
# may still be paid, the order holds its discount code.
CHECKOUT_MINUTES = 60


class PaymentsUnavailableError(AppError):
    status_code = 503
    error_type = "payments_unavailable"


@dataclass(frozen=True)
class Checkout:
    session_id: str
    url: str


@dataclass(frozen=True)
class PaymentEvent:
    # "paid", "expired", "refunded" or "seller_updated".
    kind: str
    session_id: str | None = None
    payment_id: str | None = None
    account_id: str | None = None
    seller_ready: bool = False


class PaymentGateway(Protocol):
    name: str

    def create_seller_account(self, email: str) -> str: ...

    def onboarding_link(self, account_id: str, return_url: str) -> str: ...

    def seller_ready(self, account_id: str) -> bool: ...

    def create_checkout(
        self,
        *,
        order_id: uuid.UUID,
        title: str,
        amount_cents: int,
        fee_cents: int,
        currency: str,
        seller_account: str,
        buyer_email: str,
        success_url: str,
        cancel_url: str,
    ) -> Checkout: ...

    def expire_checkout(self, session_id: str) -> None:
        """Closes a payment page nobody has paid yet."""
        ...

    def parse_event(self, payload: bytes, signature: str) -> PaymentEvent | None: ...

    def refund(self, payment_id: str) -> None: ...


class RefusedByProviderError(PaymentsUnavailableError):
    def __init__(self, code: str) -> None:
        super().__init__("The payment service refused the request.")
        self.code = code


def _error_code(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return ""


class StripeGateway:
    """Stripe's HTTP API, called directly (form-encoded), so there is no SDK to keep up."""

    name = "stripe"
    base_url = "https://api.stripe.com/v1"

    def __init__(self, secret_key: str, webhook_secret: str, timeout: float = 20) -> None:
        self._secret_key = secret_key
        self._webhook_secret = webhook_secret
        self._timeout = timeout

    def _post(self, path: str, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", path, data)

    def _request(self, method: str, path: str, data: dict[str, Any] | None) -> dict[str, Any]:
        try:
            response = httpx.request(
                method,
                f"{self.base_url}{path}",
                data=data,
                auth=(self._secret_key, ""),
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise PaymentsUnavailableError("The payment service can't be reached.") from exc
        if response.status_code >= 400:
            # Stripe's message may name internal ids: keep it out of the answer.
            raise RefusedByProviderError(_error_code(response))
        result: dict[str, Any] = response.json()
        return result

    def create_seller_account(self, email: str) -> str:
        account = self._post(
            "/accounts",
            {
                "type": "express",
                "email": email,
                "capabilities[card_payments][requested]": "true",
                "capabilities[transfers][requested]": "true",
            },
        )
        return str(account["id"])

    def onboarding_link(self, account_id: str, return_url: str) -> str:
        link = self._post(
            "/account_links",
            {
                "account": account_id,
                "type": "account_onboarding",
                "return_url": return_url,
                "refresh_url": return_url,
            },
        )
        return str(link["url"])

    def seller_ready(self, account_id: str) -> bool:
        account = self._request("GET", f"/accounts/{account_id}", None)
        return bool(account.get("charges_enabled")) and bool(account.get("details_submitted"))

    def create_checkout(
        self,
        *,
        order_id: uuid.UUID,
        title: str,
        amount_cents: int,
        fee_cents: int,
        currency: str,
        seller_account: str,
        buyer_email: str,
        success_url: str,
        cancel_url: str,
    ) -> Checkout:
        session = self._post(
            "/checkout/sessions",
            {
                "mode": "payment",
                "client_reference_id": str(order_id),
                "customer_email": buyer_email,
                "success_url": success_url,
                "cancel_url": cancel_url,
                "line_items[0][quantity]": "1",
                "line_items[0][price_data][currency]": currency.lower(),
                "line_items[0][price_data][unit_amount]": str(amount_cents),
                "line_items[0][price_data][product_data][name]": title[:200],
                "payment_intent_data[application_fee_amount]": str(fee_cents),
                "payment_intent_data[transfer_data][destination]": seller_account,
                "payment_intent_data[metadata][order_id]": str(order_id),
                "metadata[order_id]": str(order_id),
                "expires_at": str(int(time.time()) + CHECKOUT_MINUTES * 60),
            },
        )
        return Checkout(session_id=str(session["id"]), url=str(session["url"]))

    def expire_checkout(self, session_id: str) -> None:
        self._post(f"/checkout/sessions/{session_id}/expire", {})

    def refund(self, payment_id: str) -> None:
        """Gives the buyer the whole amount back: taken back from the author's account, with
        the platform's fee returned too."""
        try:
            self._post(
                "/refunds",
                {
                    "payment_intent": payment_id,
                    "reverse_transfer": "true",
                    "refund_application_fee": "true",
                },
            )
        except RefusedByProviderError as exc:
            if exc.code != "charge_already_refunded":
                raise

    def parse_event(self, payload: bytes, signature: str) -> PaymentEvent | None:
        """The event, once its signature is verified; None for kinds that don't matter here.
        Raises InvalidRequestError when the signature is missing, wrong or too old."""
        verify_stripe_signature(payload, signature, self._webhook_secret)
        event = json.loads(payload)
        kind, obj = event.get("type"), event.get("data", {}).get("object", {})
        if kind == "checkout.session.completed" and obj.get("payment_status") == "paid":
            return PaymentEvent(
                "paid", session_id=obj.get("id"), payment_id=obj.get("payment_intent")
            )
        if kind == "checkout.session.async_payment_succeeded":
            return PaymentEvent(
                "paid", session_id=obj.get("id"), payment_id=obj.get("payment_intent")
            )
        if kind in ("checkout.session.expired", "checkout.session.async_payment_failed"):
            return PaymentEvent("expired", session_id=obj.get("id"))
        if kind == "charge.refunded" and obj.get("refunded"):
            return PaymentEvent("refunded", payment_id=obj.get("payment_intent"))
        if kind == "account.updated":
            return PaymentEvent(
                "seller_updated",
                account_id=obj.get("id"),
                seller_ready=bool(obj.get("charges_enabled"))
                and bool(obj.get("details_submitted")),
            )
        return None


def verify_stripe_signature(
    payload: bytes, header: str, secret: str, now: float | None = None
) -> None:
    """Stripe-Signature: "t=<unix time>,v1=<hex hmac-sha256 of 't.payload'>[,v1=…]"."""
    parts: dict[str, list[str]] = {}
    for piece in header.split(","):
        key, _, value = piece.strip().partition("=")
        parts.setdefault(key, []).append(value)
    try:
        timestamp = int(parts["t"][0])
    except (KeyError, IndexError, ValueError):
        raise InvalidRequestError("Invalid signature.") from None
    expected = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256
    ).hexdigest()
    if not any(hmac.compare_digest(expected, given) for given in parts.get("v1", [])):
        raise InvalidRequestError("Invalid signature.")
    if abs((now if now is not None else time.time()) - timestamp) > SIGNATURE_TOLERANCE:
        raise InvalidRequestError("Invalid signature.")


def build_gateway(settings: Settings) -> PaymentGateway | None:
    if settings.payments_provider == "stripe":
        return StripeGateway(
            settings.stripe_secret_key.get_secret_value(),
            settings.stripe_webhook_secret.get_secret_value(),
        )
    return None


@lru_cache
def _configured_gateway() -> PaymentGateway | None:
    return build_gateway(get_settings())


def get_payment_gateway() -> PaymentGateway | None:
    """FastAPI dependency (tests override it with a fake). None: payments are off."""
    return _configured_gateway()


def _need(gateway: PaymentGateway | None) -> PaymentGateway:
    if gateway is None:
        raise ConflictError(
            "Paid courses aren't available on this server.",
            details={"reason": "payments_unavailable"},
        )
    return gateway


def fee_for(amount_cents: int, percent: int) -> int:
    return amount_cents * percent // 100


# --- The author's side ---


def payout_status(user: User, gateway: PaymentGateway | None) -> PayoutStatus:
    settings = get_settings()
    return PayoutStatus(
        enabled=gateway is not None,
        account=user.payout_account_id is not None,
        ready=gateway is not None and user.payout_ready,
        fee_percent=settings.platform_fee_percent,
        price_min_cents=settings.price_min_cents,
        price_max_cents=settings.price_max_cents,
    )


def refresh_payout(db: Session, user: User, gateway: PaymentGateway | None) -> PayoutStatus:
    """Asks the provider whether the author's account can take payments now (they come back
    from the onboarding pages before the webhook may have arrived)."""
    if gateway is not None and user.payout_account_id and not user.payout_ready:
        user.payout_ready = gateway.seller_ready(user.payout_account_id)
        db.commit()
    return payout_status(user, gateway)


def start_onboarding(db: Session, user: User, gateway: PaymentGateway | None) -> str:
    """The provider's page where the author enters who they are and where to be paid."""
    gateway = _need(gateway)
    if user.payout_account_id is None:
        user.payout_account_id = gateway.create_seller_account(user.email)
        user.payout_ready = False
        db.commit()
    return_url = f"{get_settings().public_app_url.rstrip('/')}/marketplace/sales?payments=return"
    return gateway.onboarding_link(user.payout_account_id, return_url)


def check_price(user: User, price_cents: int, gateway: PaymentGateway | None) -> None:
    """A price the author may publish with."""
    if price_cents == 0:
        return
    settings = get_settings()
    if gateway is None:
        raise ConflictError(
            "Paid courses aren't available on this server: publish it for free.",
            details={"reason": "payments_unavailable"},
        )
    if not settings.price_min_cents <= price_cents <= settings.price_max_cents:
        raise InvalidRequestError(
            f"The price must be between {settings.price_min_cents / 100:.2f} and "
            f"{settings.price_max_cents / 100:.2f}, or free."
        )
    if not user.payout_ready:
        raise ConflictError(
            "Set up payments first, so buyers can pay you.",
            details={"reason": "payout_not_ready"},
        )


# --- The buyer's side ---


def _usable(db: Session, discount: MarketplaceDiscount, buyer_id: uuid.UUID) -> bool:
    if discount.expires_at is not None and _aware(discount.expires_at) <= utc_now():
        return False
    if discount.max_uses is None:
        return True
    # Payment pages open right now may all be paid: each holds one use. The buyer's own don't
    # count, since starting again closes them.
    held = db.scalar(
        select(func.count())
        .select_from(MarketplaceOrder)
        .where(
            MarketplaceOrder.listing_id == discount.listing_id,
            MarketplaceOrder.discount_code == discount.code,
            MarketplaceOrder.buyer_id != buyer_id,
            _open_page(),
        )
    )
    return discount.used_count + (held or 0) < discount.max_uses


def _open_page() -> ColumnElement[bool]:
    """Orders whose payment page may still be paid (some margin for clocks and delivery)."""
    oldest = utc_now() - timedelta(minutes=CHECKOUT_MINUTES + 5)
    return and_(MarketplaceOrder.status == PENDING, MarketplaceOrder.created_at > oldest)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _discount(
    db: Session, listing: MarketplaceListing, code: str, buyer_id: uuid.UUID
) -> MarketplaceDiscount:
    """The code, if it can be used now (422 `invalid_code` otherwise)."""
    row = db.scalar(
        select(MarketplaceDiscount).where(
            MarketplaceDiscount.listing_id == listing.id,
            MarketplaceDiscount.code == code.strip().upper(),
        )
    )
    if row is None or not _usable(db, row, buyer_id):
        raise InvalidRequestError(
            "This code isn't valid for this course.", details={"reason": "invalid_code"}
        )
    return row


def discounted(price_cents: int, percent_off: int) -> int:
    """Never under the smallest amount a payment can be."""
    return max(get_settings().price_min_cents, price_cents * (100 - percent_off) // 100)


def quote(db: Session, buyer: User, listing_id: uuid.UUID, code: str) -> DiscountQuote:
    listing = db.get(MarketplaceListing, listing_id)
    if listing is None or listing.status != "PUBLISHED":
        raise NotFoundError("Listing not found")
    row = _discount(db, listing, code, buyer.id)
    return DiscountQuote(
        code=row.code,
        percent_off=row.percent_off,
        price_cents=discounted(listing.price_cents, row.percent_off),
        currency=listing.currency,
    )


def _own_listing(db: Session, user: User, course_id: uuid.UUID) -> MarketplaceListing:
    listing = db.scalar(
        select(MarketplaceListing).where(
            MarketplaceListing.source_course_id == course_id,
            MarketplaceListing.author_id == user.id,
        )
    )
    if listing is None:
        raise NotFoundError("Listing not found")
    return listing


def _discount_read(row: MarketplaceDiscount) -> DiscountRead:
    return DiscountRead(
        id=row.id,
        code=row.code,
        percent_off=row.percent_off,
        max_uses=row.max_uses,
        used_count=row.used_count,
        expires_at=row.expires_at,
    )


def discounts(db: Session, user: User, course_id: uuid.UUID) -> list[DiscountRead]:
    listing = _own_listing(db, user, course_id)
    rows = db.scalars(
        select(MarketplaceDiscount)
        .where(MarketplaceDiscount.listing_id == listing.id)
        .order_by(MarketplaceDiscount.created_at.desc())
    ).all()
    return [_discount_read(row) for row in rows]


def create_discount(
    db: Session, user: User, course_id: uuid.UUID, payload: DiscountCreate
) -> DiscountRead:
    listing = _own_listing(db, user, course_id)
    code = payload.code.upper()
    taken = db.scalar(
        select(MarketplaceDiscount.id).where(
            MarketplaceDiscount.listing_id == listing.id, MarketplaceDiscount.code == code
        )
    )
    if taken is not None:
        raise ConflictError("This code already exists.", details={"reason": "code_exists"})
    count = db.scalar(
        select(func.count())
        .select_from(MarketplaceDiscount)
        .where(MarketplaceDiscount.listing_id == listing.id)
    )
    if (count or 0) >= MAX_DISCOUNTS:
        raise InvalidRequestError(f"At most {MAX_DISCOUNTS} codes per course.")
    row = MarketplaceDiscount(
        listing_id=listing.id,
        code=code,
        percent_off=payload.percent_off,
        max_uses=payload.max_uses,
        expires_at=utc_now() + timedelta(days=payload.days) if payload.days else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _discount_read(row)


def delete_discount(db: Session, user: User, course_id: uuid.UUID, discount_id: uuid.UUID) -> None:
    listing = _own_listing(db, user, course_id)
    row = db.get(MarketplaceDiscount, discount_id)
    if row is not None and row.listing_id == listing.id:
        db.delete(row)
        db.commit()


def checkout(
    db: Session,
    buyer: User,
    listing_id: uuid.UUID,
    gateway: PaymentGateway | None,
    code: str = "",
) -> str:
    """Starts a purchase and returns the payment page's address."""
    gateway = _need(gateway)
    listing = db.get(MarketplaceListing, listing_id)
    if listing is None or listing.status != "PUBLISHED":
        raise NotFoundError("Listing not found")
    if listing.author_id == buyer.id:
        raise ConflictError("This is your own course.", details={"reason": "own_listing"})
    if listing.price_cents <= 0:
        raise ConflictError("This course is free.", details={"reason": "free_listing"})
    has_access = db.scalar(
        select(MarketplaceAcquisition.id).where(
            MarketplaceAcquisition.listing_id == listing.id,
            MarketplaceAcquisition.user_id == buyer.id,
        )
    )
    if has_access is not None:
        raise ConflictError("You already have this course.", details={"reason": "already_acquired"})
    seller = db.get(User, listing.author_id)
    if seller is None or not seller.payout_ready or not seller.payout_account_id:
        raise ConflictError(
            "The author can't take payments right now.", details={"reason": "seller_not_ready"}
        )
    settings = get_settings()
    discount = _discount(db, listing, code, buyer.id) if code.strip() else None
    amount = (
        discounted(listing.price_cents, discount.percent_off) if discount else listing.price_cents
    )
    order = MarketplaceOrder(
        id=uuid.uuid4(),
        listing_id=listing.id,
        buyer_id=buyer.id,
        seller_id=seller.id,
        amount_cents=amount,
        discount_code=discount.code if discount else None,
        fee_cents=fee_for(amount, settings.platform_fee_percent),
        currency=listing.currency,
        provider=gateway.name,
    )
    _close_open_pages(db, gateway, buyer, listing)
    db.add(order)
    base = settings.public_app_url.rstrip("/")
    request: dict[str, Any] = {
        "order_id": order.id,
        "title": listing.title,
        "amount_cents": amount,
        "fee_cents": order.fee_cents,
        "currency": listing.currency,
        "seller_account": seller.payout_account_id,
        "buyer_email": buyer.email,
        "success_url": f"{base}/marketplace/{listing.id}?order={order.id}",
        "cancel_url": f"{base}/marketplace/{listing.id}?cancelled=1",
    }
    # Saved before asking the provider, which may take seconds: nothing stays locked meanwhile.
    db.commit()
    try:
        session = gateway.create_checkout(**request)
    except AppError:
        order.status = EXPIRED
        db.commit()
        raise
    order.provider_session_id = session.session_id
    db.commit()
    return session.url


def _close_open_pages(
    db: Session, gateway: PaymentGateway, buyer: User, listing: MarketplaceListing
) -> None:
    """The buyer starts again (another tab, a code typed later): a payment page they left open
    can't be paid as well."""
    left_open = db.execute(
        select(MarketplaceOrder.id, MarketplaceOrder.provider_session_id).where(
            MarketplaceOrder.buyer_id == buyer.id,
            MarketplaceOrder.listing_id == listing.id,
            MarketplaceOrder.provider_session_id.is_not(None),
            _open_page(),
        )
    ).all()
    db.commit()  # nothing locked while the provider is asked
    for order_id, session_id in left_open:
        try:
            gateway.expire_checkout(session_id)
        except AppError:
            continue  # already paid or expired there: its event says which
        db.execute(
            update(MarketplaceOrder)
            .where(MarketplaceOrder.id == order_id, MarketplaceOrder.status == PENDING)
            .values(status=EXPIRED)
        )
        db.commit()


# --- What the provider tells us ---


def _move(
    db: Session, order: MarketplaceOrder, before: tuple[str, ...], after: str, **values: Any
) -> bool:
    """Changes the order's status, unless somebody else has already: the same event delivered
    twice, or two presses of a button, may be running at the same time."""
    moved = db.execute(
        update(MarketplaceOrder)
        .where(MarketplaceOrder.id == order.id, MarketplaceOrder.status.in_(before))
        .values(status=after, **values)
        .returning(MarketplaceOrder.id)
        .execution_options(synchronize_session=False)
    ).first()
    db.refresh(order)
    return moved is not None


def apply_event(db: Session, event: PaymentEvent) -> tuple[MarketplaceOrder, str] | None:
    """Applies a verified event. Returns the order with "paid" when it has just been paid (the
    caller gives access and commits) or "refunded" (the caller removes access); otherwise
    None. Safe to receive twice."""
    if event.kind == "seller_updated" and event.account_id:
        seller = db.scalar(select(User).where(User.payout_account_id == event.account_id))
        if seller is not None:
            seller.payout_ready = event.seller_ready
            db.commit()
        return None
    order: MarketplaceOrder | None = None
    if event.session_id:
        order = db.scalar(
            select(MarketplaceOrder).where(MarketplaceOrder.provider_session_id == event.session_id)
        )
    elif event.payment_id:
        order = db.scalar(
            select(MarketplaceOrder).where(MarketplaceOrder.provider_payment_id == event.payment_id)
        )
    if order is None:
        return None
    # Money that arrives late (the page had expired here) is money all the same.
    if event.kind == "paid":
        if not _move(db, order, (PENDING, EXPIRED), PAID, paid_at=utc_now()):
            return None
        order.provider_payment_id = event.payment_id
        if order.discount_code:
            db.execute(
                update(MarketplaceDiscount)
                .where(
                    MarketplaceDiscount.listing_id == order.listing_id,
                    MarketplaceDiscount.code == order.discount_code,
                )
                .values(used_count=MarketplaceDiscount.used_count + 1)
            )
        return order, "paid"
    if event.kind == "refunded" and _move(db, order, (PAID,), REFUNDED, refunded_at=utc_now()):
        return order, "refunded"
    if event.kind == "expired" and order.status == PENDING:
        order.status = EXPIRED
        db.commit()
    return None


def refund(
    db: Session, user: User, order_id: uuid.UUID, gateway: PaymentGateway | None
) -> MarketplaceOrder:
    """The author (or an administrator) gives a buyer their money back. The order becomes
    REFUNDED; the caller takes the access back and commits."""
    gateway = _need(gateway)
    order = db.get(MarketplaceOrder, order_id)
    if order is None or (order.seller_id != user.id and not user.is_admin):
        raise NotFoundError("Order not found")
    if order.status != PAID or not order.provider_payment_id:
        raise ConflictError("This order can't be refunded.", details={"reason": "not_refundable"})
    gateway.refund(order.provider_payment_id)
    if not _move(db, order, (PAID,), REFUNDED, refunded_at=utc_now()):
        return order  # the provider's own message, or a second press, got here first
    listing = db.get(MarketplaceListing, order.listing_id)
    notifications.notify(
        db,
        order.buyer_id,
        "order_refunded",
        actor_id=order.seller_id,
        data={
            "listing_id": str(order.listing_id),
            "title": listing.title if listing else "",
            "amount_cents": order.amount_cents,
            "currency": order.currency,
        },
        link=f"/marketplace/{order.listing_id}",
    )
    return order


def paid_otherwise(db: Session, order: MarketplaceOrder) -> bool:
    """Whether the buyer has paid for the same course with another order: refunding this one
    (a double payment) doesn't take the course away."""
    other = db.scalar(
        select(MarketplaceOrder.id).where(
            MarketplaceOrder.buyer_id == order.buyer_id,
            MarketplaceOrder.listing_id == order.listing_id,
            MarketplaceOrder.id != order.id,
            MarketplaceOrder.status == PAID,
        )
    )
    return other is not None


def notify_sale(db: Session, order: MarketplaceOrder, listing: MarketplaceListing) -> None:
    if order.seller_id is None:
        return
    notifications.notify(
        db,
        order.seller_id,
        "course_sold",
        actor_id=order.buyer_id,
        data={
            "listing_id": str(listing.id),
            "title": listing.title,
            "amount_cents": order.amount_cents - order.fee_cents,
            "currency": order.currency,
        },
        link="/marketplace/sales",
    )


def sales(db: Session, seller: User) -> Sales:
    rows = db.execute(
        select(MarketplaceOrder, MarketplaceListing.title)
        .join(MarketplaceListing, MarketplaceListing.id == MarketplaceOrder.listing_id)
        .where(
            MarketplaceOrder.seller_id == seller.id,
            MarketplaceOrder.status.in_((PAID, REFUNDED)),
        )
        .order_by(MarketplaceOrder.paid_at.desc())
        .limit(200)
    ).all()
    totals = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(MarketplaceOrder.amount_cents), 0),
            func.coalesce(func.sum(MarketplaceOrder.fee_cents), 0),
        ).where(MarketplaceOrder.seller_id == seller.id, MarketplaceOrder.status == PAID)
    ).one()
    return Sales(
        count=int(totals[0]),
        gross_cents=int(totals[1]),
        net_cents=int(totals[1]) - int(totals[2]),
        currency="EUR",
        items=[
            Sale(
                id=order.id,
                listing_id=order.listing_id,
                title=title,
                amount_cents=order.amount_cents,
                net_cents=order.amount_cents - order.fee_cents,
                currency=order.currency,
                paid_at=order.paid_at or order.created_at,
                refunded=order.status == REFUNDED,
                discount_code=order.discount_code,
            )
            for order, title in rows
        ],
    )
