"""The rules in SPEC.md section 3, written separately from the contenders.

Each function takes a request (or a list of them) and returns the expected reply (or a list).
A call that must fail raises `Fail`; for streaming replies, `Fail.replies` holds what comes first.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import grpc
from schema import pb

U64 = 2**64 - 1
FNV0 = 0xCBF29CE484222325
MAX_CENTS = 100_000_000
MAX_USER = 1_000_000_000
TAX_BPS = {"CA": 725, "NY": 400, "TX": 625}

FIRST = "Ada Bo Chidi Dana Elif Femi Grace Hiro".split()
LAST = "Ito Jones Khan Lopez Moreau Novak Okafor Park".split()
CITY = ["Austin", "Boston", "Chicago", "Denver", "Fresno", "New York", "Portland", "Seattle"]
REGION = "TX MA IL CO CA NY OR WA".split()
ADJECTIVE = "Bright Compact Durable Folding Heavy Light Quiet Smart".split()
NOUN = "Backpack Camera Desk Fan Kettle Lamp Mixer Speaker".split()
COLOR = "amber black blue green grey red teal white".split()


class Fail(Exception):
    def __init__(self, code: grpc.StatusCode, replies: list[Any] | None = None) -> None:
        super().__init__(code.name)
        self.code = code
        self.replies = replies or []


def _require(ok: bool, replies: list[Any] | None = None) -> None:
    if not ok:
        raise Fail(grpc.StatusCode.INVALID_ARGUMENT, replies)


def mix(x: int) -> int:
    x = (x + 0x9E3779B97F4A7C15) & U64
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & U64
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & U64
    return x ^ (x >> 31)


def fnv(h: int, data: bytes) -> int:
    for byte in data:
        h = ((h ^ byte) * 0x100000001B3) & U64
    return h


def usd(cents: int) -> Any:
    return pb.Money(cents=cents, currency="USD")


def _price(owner: Any, field: str) -> int:
    money = getattr(owner, field)
    _require(owner.HasField(field) and money.currency == "USD" and 0 <= money.cents <= MAX_CENTS)
    return money.cents


def get_user(req: Any) -> Any:
    _require(req.user_id != 0)
    if req.user_id > MAX_USER:
        raise Fail(grpc.StatusCode.NOT_FOUND)
    h = mix(req.user_id)
    first, last = FIRST[h % 8], LAST[(h >> 8) % 8]
    user = pb.User(
        user_id=req.user_id,
        name=f"{first} {last}",
        email=f"{first}.{last}.{req.user_id}@example.com".lower(),
        tier=1 + (h >> 16) % 3,
        roles=["buyer"] + ["reviewer"] * (h >> 24 & 1) + ["seller"] * (h >> 25 & 1),
        created_ms=1_600_000_000_000 + h % 100_000_000_000,
    )
    if req.include_address:
        place = (h >> 40) % 8
        user.address.CopyFrom(
            pb.Address(
                line1=f"{1 + (h >> 32) % 999} Main St",
                city=CITY[place],
                region=REGION[place],
                postal_code=f"{(h >> 44) % 100_000:05}",
                country="US",
            )
        )
    return user


def product(q: int, i: int, category: str) -> Any:
    p = mix((q + i) & U64)
    attributes = {"color": COLOR[(p >> 48) % 8]}
    if category:
        attributes["category"] = category
    return pb.Product(
        sku=f"SKU-{p & 0xFFFFFFFF:08X}",
        title=f"{ADJECTIVE[(p >> 32) % 8]} {NOUN[(p >> 40) % 8]}",
        price=usd(100 + (p >> 8) % 100_000),
        dimensions=pb.Dimensions(
            width_mm=10 + (p >> 4) % 990,
            height_mm=10 + (p >> 14) % 990,
            depth_mm=10 + (p >> 24) % 990,
            weight_kg=((p >> 34) % 10_000) / 8,
        ),
        attributes=attributes,
    )


def search_products(req: Any) -> Any:
    query = req.query.encode()
    _require(1 <= len(query) <= 100 and 1 <= req.page_size <= 100)
    q = fnv(FNV0, query)
    total = 20 + q % 180
    numbers = range(total)[req.page * req.page_size : (req.page + 1) * req.page_size]
    products = [product(q, i, req.category) for i in numbers]
    if req.HasField("max_cents"):
        products = [p for p in products if p.price.cents <= req.max_cents]
    more = (req.page + 1) * req.page_size < total
    return pb.SearchProductsResponse(products=products, total=total, next_page=req.page + 1 if more else 0)


def quote_cart(cart: Any) -> Any:
    _require(1 <= len(cart.lines) <= 1000 and len(cart.discounts) <= 10)
    subtotal = 0
    for line in cart.lines:
        _require(1 <= line.quantity <= 1000)
        subtotal += line.quantity * _price(line, "unit_price")
    left = subtotal
    for discount in cart.discounts:
        kind = discount.WhichOneof("kind")
        _require(kind is not None)
        if kind == "percent_bps":
            _require(discount.percent_bps <= 10_000)
            left -= left * discount.percent_bps // 10_000
        else:
            left -= min(left, _price(discount, "amount_off"))
    tax = left * TAX_BPS.get(cart.ship_to.region, 0) // 10_000
    return pb.Quote(subtotal=usd(subtotal), discount=usd(subtotal - left), tax=usd(tax), total=usd(left + tax))


def place_order(req: Any) -> Any:
    _require(req.user_id != 0 and req.HasField("cart"))
    quote = quote_cart(req.cart)
    method = req.payment.WhichOneof("method")
    _require(method is not None and len(req.idempotency_key) == 16)
    if method == "card_last4":
        digits = req.payment.card_last4
        _require(len(digits) == 4 and all(d in "0123456789" for d in digits))
        label = f"card ****{digits}"
    else:
        _require(req.payment.wallet_token != "")
        label = "wallet"
    if req.user_id > MAX_USER:
        raise Fail(grpc.StatusCode.NOT_FOUND)
    total = quote.total.cents
    if total > MAX_CENTS:
        raise Fail(grpc.StatusCode.FAILED_PRECONDITION)
    a, b = (int.from_bytes(req.idempotency_key[at : at + 8], "little") for at in (0, 8))
    return pb.Order(
        order_id=mix(req.user_id ^ total ^ a ^ b),
        user_id=req.user_id,
        status=pb.ORDER_STATUS_PLACED,
        quote=quote,
        payment_label=label,
    )


def reprice_catalog(req: Any) -> Any:
    _require(abs(req.change_bps) <= 10_000 and req.HasField("catalog"))
    catalog = pb.Catalog()
    catalog.CopyFrom(req.catalog)
    count = total = 0

    def visit(categories: Any, depth: int) -> None:
        nonlocal count, total
        for category in categories:
            _require(depth <= 8)
            for item in category.products:
                item.price.cents = _price(item, "price") * (10_000 + req.change_bps) // 10_000
                count += 1
                total += item.price.cents
            visit(category.children, depth + 1)

    visit(catalog.categories, 1)
    catalog.revision = (catalog.revision + 1) & U64
    catalog.product_count = count
    catalog.total.CopyFrom(usd(total))
    return catalog


def watch_prices(req: Any) -> list[Any]:
    _require(req.sku != "" and 1 <= req.start_cents <= MAX_CENTS and 1 <= req.count <= 100_000)
    ticks, price = [], req.start_cents
    for i in range(req.count):
        after = min(max(price + mix((req.seed + i) & U64) % 201 - 100, 1), MAX_CENTS)
        ticks.append(pb.PriceTick(sequence=i, price=usd(after), change_cents=after - price))
        price = after
    return ticks


def record_events(events: Iterable[Any]) -> Any:
    summary = pb.EventSummary(checksum=FNV0, kind_counts=[0, 0, 0])
    for n, event in enumerate(events):
        _require(event.sequence == n and 1 <= event.kind <= 3)
        summary.count += 1
        summary.payload_bytes += len(event.payload)
        summary.checksum = fnv(summary.checksum, event.payload)
        summary.value_sum += event.value
        summary.kind_counts[event.kind - 1] += 1
    return summary


def sync_stock(updates: Iterable[Any]) -> list[Any]:
    on_hand, checksum, levels = [0] * 16, 0, []
    for n, update in enumerate(updates):
        _require(update.sequence == n and update.sku != "" and update.warehouse <= 15, levels)
        on_hand[update.warehouse] += update.delta
        now = on_hand[update.warehouse]
        if now < 0:
            raise Fail(grpc.StatusCode.FAILED_PRECONDITION, levels)
        checksum = mix(checksum ^ now ^ n)
        levels.append(pb.StockLevel(sequence=n, sku=update.sku, on_hand=now, low=now < 10, checksum=checksum))
    return levels
