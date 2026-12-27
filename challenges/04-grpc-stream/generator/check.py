#!/usr/bin/env python3
"""Calls every RPC on a running server and compares it with reference.py (SPEC.md section 5).

Prints {"calls": ..., "failed": ...} as seen from this side, so the harness can compare them
with the server's own counts. Exits with code 1 and lists every mismatch if there are any.
"""

from __future__ import annotations

import argparse
import json
import queue
import sys
import time
from collections.abc import Callable
from typing import Any

import grpc
import reference
from generate import catalog_request, loads
from schema import SERVICE, pb

TIMEOUT_S = 20
OK = grpc.StatusCode.OK
INTERNAL = grpc.StatusCode.INTERNAL
UNIMPLEMENTED = grpc.StatusCode.UNIMPLEMENTED

USD = reference.usd
KEY = bytes(range(16))

Outcome = tuple[grpc.StatusCode, list[Any]]


class Client:
    def __init__(self, port: int) -> None:
        self.channel = grpc.insecure_channel(f"127.0.0.1:{port}")
        self.calls = self.failed = 0
        self.problems: list[str] = []

    def raw(self, method: str, bodies: Any, reply_type: Any) -> Outcome:
        """Send already encoded messages. All four call types look the same on the wire."""
        rpc = self.channel.stream_stream(f"/{SERVICE}/{method}", response_deserializer=reply_type.FromString)
        self.calls += 1
        replies: list[Any] = []
        call = rpc(iter(bodies), timeout=TIMEOUT_S)
        try:
            replies.extend(call)
        except grpc.RpcError:
            self.failed += 1
            if not call.details() and call.code() != UNIMPLEMENTED:
                self.problems.append(f"{method}: {call.code().name} without a message")
        return call.code(), replies

    def check(self, name: str, got: Outcome, want: Outcome) -> None:
        if got[0] != want[0]:
            self.problems.append(f"{name}: expected {want[0].name}, got {got[0].name}")
        elif got[1] != want[1]:
            at = next((i for i, (g, w) in enumerate(zip(got[1], want[1])) if g != w), None)
            detail = f"{len(want[1])} replies expected, got {len(got[1])}"
            if at is not None:
                detail = f"reply {at} differs\n    expected {str(want[1][at])[:600]!r}\n    got      {str(got[1][at])[:600]!r}"
            self.problems.append(f"{name}: {detail}")


def expected(rule: Callable[[Any], Any], request: Any) -> Outcome:
    try:
        result = rule(request)
    except reference.Fail as fail:
        return fail.code, fail.replies
    return OK, result if isinstance(result, list) else [result]


def cart(*lines: tuple[int, int], discounts: list[Any] | None = None, region: str | None = None) -> Any:
    return pb.Cart(
        lines=[pb.CartLine(sku=f"S{i}", quantity=q, unit_price=USD(c)) for i, (q, c) in enumerate(lines)],
        discounts=discounts or [],
        ship_to=pb.Address(region=region) if region is not None else None,
    )


def order(**changes: Any) -> Any:
    fields = dict(user_id=7, cart=cart((2, 1500), region="NY"), payment=pb.Payment(card_last4="0042"), idempotency_key=KEY)
    return pb.PlaceOrderRequest(**{**fields, **changes})


def nested(depth: int) -> Any:
    req = pb.RepriceCatalogRequest(change_bps=-333, catalog=pb.Catalog(revision=reference.U64))
    level = req.catalog.categories
    for i in range(depth):
        category = level.add(name=f"depth {i + 1}")
        category.products.append(reference.product(5, i, ""))
        level = category.children
    return req


def priced(money: Any) -> Any:
    category = pb.Category(products=[pb.Product(sku="x", price=money)])
    return pb.RepriceCatalogRequest(catalog=pb.Catalog(categories=[category]))


def updates(*rows: tuple[int, int, int], sku: str = "A") -> list[Any]:
    return [pb.StockUpdate(sequence=s, warehouse=w, delta=d, sku=sku) for s, w, d in rows]


def events(*rows: tuple[int, int]) -> list[Any]:
    return [pb.Event(sequence=s, kind=k, payload=bytes([s % 256]) * (s * 37 % 90), value=s / 4 - 3) for s, k in rows]


def unary_cases() -> list[tuple[str, Callable[[Any], Any], Any, list[Any]]]:
    """(method, rule, reply type, requests)"""
    bad_prices = [None, USD(-1), USD(100_000_001), pb.Money(cents=5, currency="EUR"), pb.Money(cents=5)]
    percent = lambda bps: pb.Discount(percent_bps=bps)  # noqa: E731
    amount = lambda cents: pb.Discount(amount_off=USD(cents))  # noqa: E731
    search = pb.SearchProductsRequest
    walk = pb.WatchPricesRequest
    return [
        ("GetUser", reference.get_user, pb.User, [
            *(pb.GetUserRequest(user_id=i * 7919 + 1, include_address=i % 2 == 0) for i in range(60)),
            pb.GetUserRequest(user_id=10**9), pb.GetUserRequest(user_id=10**9 + 1),
            pb.GetUserRequest(user_id=reference.U64), pb.GetUserRequest(),
        ]),
        ("SearchProducts", reference.search_products, pb.SearchProductsResponse, [
            *(search(query=q, page=p, page_size=s) for q in ("lamp", "Ω desk") for p in (0, 1, 2, 7) for s in (1, 33, 100)),
            search(query="lamp", page_size=100, max_cents=50_000, category="Home"),
            search(query="lamp", page_size=100, max_cents=0), search(query="lamp", page_size=10, max_cents=-1),
            search(query="lamp", page=2**32 - 1, page_size=100), search(query="q" * 100, page_size=5),
            search(query="q" * 101, page_size=5), search(query="é" * 51, page_size=5), search(page_size=5),
            search(query="lamp"), search(query="lamp", page_size=101),
        ]),
        ("QuoteCart", reference.quote_cart, pb.Quote, [
            *(cart((3, 1999), (1, 501), discounts=[percent(1000), amount(849)], region=r) for r in (None, "", "CA", "NY", "TX", "WA", "ca")),
            cart((3, 1999), (1, 501), discounts=[amount(849), percent(1000)], region="CA"),
            cart((1, 0)), cart((1, 100), discounts=[amount(101)]), cart((1, 100), discounts=[percent(10_000), amount(0)]),
            cart(*[(1000, 100_000_000)] * 1000, region="CA", discounts=[percent(1)] * 10),
            pb.Cart(), cart(*[(1, 1)] * 1001), cart((0, 5)), cart((1001, 5)),
            cart((1, 5), discounts=[percent(1)] * 11), cart((1, 5), discounts=[percent(10_001)]),
            cart((1, 5), discounts=[pb.Discount()]), cart((1, 5), discounts=[pb.Discount(amount_off=pb.Money(cents=1))]),
            *(pb.Cart(lines=[pb.CartLine(quantity=1, unit_price=m)]) for m in bad_prices),
            *(cart((1, 5), discounts=[pb.Discount(amount_off=m)]) for m in bad_prices[1:]),
        ]),
        ("PlaceOrder", reference.place_order, pb.Order, [
            order(), order(payment=pb.Payment(wallet_token="tok"), user_id=10**9, idempotency_key=b"\xff" * 16),
            order(cart=cart((1, 100_000_000))), order(cart=cart((1, 100_000_000), (1, 1))),
            order(user_id=0), order(user_id=10**9 + 1), order(user_id=10**9 + 1, cart=cart((1, 100_000_000), (1, 1))),
            order(cart=None), order(cart=pb.Cart()), order(payment=None), order(payment=pb.Payment()),
            order(payment=pb.Payment(wallet_token="")), order(idempotency_key=KEY[:15]), order(idempotency_key=KEY + b"\0"),
            *(order(payment=pb.Payment(card_last4=c)) for c in ("", "123", "12345", "12a4", "١٢")),
        ]),
        ("RepriceCatalog", reference.reprice_catalog, pb.Catalog, [
            catalog_request(3000), nested(8), nested(9), pb.RepriceCatalogRequest(catalog=pb.Catalog()),
            pb.RepriceCatalogRequest(change_bps=1), *(priced(m) for m in [USD(0), USD(99), *bad_prices]),
            *(pb.RepriceCatalogRequest(change_bps=b, catalog=catalog_request(600).catalog) for b in (-10_000, 10_000, -10_001, 10_001)),
            loads()["large16"][0][0], loads()["large256"][0][0],
        ]),
        ("WatchPrices", reference.watch_prices, pb.PriceTick, [
            walk(sku="A", start_cents=5000, count=1000, seed=42), walk(sku="A", start_cents=1, count=300, seed=reference.U64),
            walk(sku="A", start_cents=100_000_000, count=300, seed=1), walk(sku="A", start_cents=9, count=100_000),
            walk(start_cents=5, count=1), walk(sku="A", count=1), walk(sku="A", start_cents=100_000_001, count=1),
            walk(sku="A", start_cents=5), walk(sku="A", start_cents=5, count=100_001),
        ]),
    ]


def stream_cases() -> list[tuple[str, Callable[[Any], Any], Any, list[list[Any]]]]:
    return [
        ("RecordEvents", reference.record_events, pb.EventSummary, [
            [], events(*((i, 1 + i % 3) for i in range(500))),
            events((1, 1)), events((0, 1), (0, 1)), events((0, 0)), events((0, 4)), events((0, 1), (1, 2), (3, 1)),
        ]),
        ("SyncStock", reference.sync_stock, pb.StockLevel, [
            [], loads()["stream"][0], updates(*((i, i % 16, 2**31 - 1) for i in range(2000))),
            updates((0, 0, 9), (1, 0, 1), (2, 0, -10)),
            updates((0, 3, 5), (1, 3, -6), (2, 3, 1)), updates((0, 15, 1), (1, 16, 1)), updates((0, 0, 1), (2, 0, 1)),
            updates((1, 0, 1)), updates((0, 0, 1), sku=""),
        ]),
    ]


# Not valid protobuf: a length past the end, a reserved wire type, a cut-off varint, and bad UTF-8.
MALFORMED = [b"\x0a\x7fabc", b"\x0f", b"\x08\xff"]
METHODS = {
    "GetUser": (pb.User, []),
    "SearchProducts": (pb.SearchProductsResponse, [b"\x0a\x02\xc3\x28\x18\x05"]),
    "QuoteCart": (pb.Quote, [b"\x0a\x04\x0a\x02\xff\xfe"]),
    "PlaceOrder": (pb.Order, [b"\x1a\x03\x12\x01\xff"]),
    "RepriceCatalog": (pb.Catalog, [b"\x12\x05\x12\x03\x0a\x01\xff"]),
    "WatchPrices": (pb.PriceTick, [b"\x0a\x01\xff"]),
    "RecordEvents": (pb.EventSummary, []),
    "SyncStock": (pb.StockLevel, [b"\x12\x01\xff"]),
}


def check_interactive(client: Client) -> None:
    """Send one update at a time, each only after the reply to the last."""
    todo: queue.SimpleQueue[Any] = queue.SimpleQueue()
    sent = updates(*((i, 0, 3) for i in range(20)))
    rpc = client.channel.stream_stream(f"/{SERVICE}/SyncStock", pb.StockUpdate.SerializeToString, pb.StockLevel.FromString)
    client.calls += 1
    call = rpc(iter(todo.get, None), timeout=TIMEOUT_S)
    replies = []
    try:
        for update in sent:
            todo.put(update)
            replies.append(next(call))
    except (grpc.RpcError, StopIteration):
        client.failed += 1
    todo.put(None)
    client.check("SyncStock, one update at a time", (call.code() or OK, replies), (OK, reference.sync_stock(sent)))


def check_stalled_reader(client: Client) -> None:
    """Send far more than the buffers hold, without reading. The server must stop taking updates."""
    sent = updates(*((i, i % 16, 1) for i in range(12_000)), sku="S" * 1000)
    taken = 0

    def feed() -> Any:
        nonlocal taken
        for update in sent:
            yield update
            taken += 1

    rpc = client.channel.stream_stream(f"/{SERVICE}/SyncStock", pb.StockUpdate.SerializeToString, pb.StockLevel.FromString)
    client.calls += 1
    call = rpc(feed(), timeout=2 * TIMEOUT_S)
    before = -1
    while taken != before:  # until no update has been accepted for a while
        before = taken
        time.sleep(0.5)
    if taken == len(sent):
        client.problems.append(f"SyncStock, stalled reader: the server took all {taken} updates without waiting")
    try:
        replies = list(call)
    except grpc.RpcError:
        client.failed += 1
        replies = []
    client.check("SyncStock, reading again after a stall", (call.code(), replies), (OK, reference.sync_stock(sent)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, required=True)
    client = Client(parser.parse_args().port)

    for method, rule, reply_type, requests in unary_cases():
        for i, request in enumerate(requests):
            got = client.raw(method, [request.SerializeToString()], reply_type)
            client.check(f"{method} case {i}", got, expected(rule, request))
    for method, rule, reply_type, streams in stream_cases():
        for i, messages in enumerate(streams):
            got = client.raw(method, [m.SerializeToString() for m in messages], reply_type)
            client.check(f"{method} case {i}", got, expected(rule, messages))
    check_interactive(client)
    check_stalled_reader(client)

    for method, (reply_type, bad_text) in METHODS.items():
        for body in [*MALFORMED, *bad_text]:
            client.check(f"{method} malformed {body.hex()}", client.raw(method, [body], reply_type), (INTERNAL, []))
    good = pb.StockUpdate(sku="A", delta=50)
    first = reference.sync_stock([good])
    got = client.raw("SyncStock", [good.SerializeToString(), MALFORMED[0]], pb.StockLevel)
    client.check("SyncStock malformed after a good update", got, (INTERNAL, first))
    client.check("unknown method", client.raw("Missing", [b""], pb.User), (UNIMPLEMENTED, []))

    for problem in client.problems:
        print(problem, file=sys.stderr)
    print(json.dumps({"calls": client.calls, "failed": client.failed}))
    return 1 if client.problems else 0


if __name__ == "__main__":
    sys.exit(main())
