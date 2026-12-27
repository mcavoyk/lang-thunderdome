#!/usr/bin/env python3
"""Writes the request bodies h2load sends, and the exact size of each correct reply.

Output (generated/ by default):
  <load>.bin    gRPC-framed request body, the same for every call
  sizes.json    {"<load>": {"messages": replies per call, "reply_bytes": framed bytes per call}}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import reference
from schema import pb

ROOT = Path(__file__).resolve().parent.parent
# Enough that one stream's replies don't fit in the server's send buffers (64 KB in grpc-go), so
# the handler itself has to wait for the reader.
STREAM_MESSAGES = 2500


def frame(messages: list[Any]) -> bytes:
    encoded = [m.SerializeToString(deterministic=True) for m in messages]
    return b"".join(struct.pack(">BI", 0, len(e)) + e for e in encoded)


def catalog_request(target_bytes: int) -> Any:
    """A catalog three categories deep, filled until the request is about `target_bytes`."""
    req = pb.RepriceCatalogRequest(change_bps=250)
    req.catalog.revision = 41
    leaves = []
    for top in range(4):
        category = req.catalog.categories.add(name=f"Department {top}")
        for mid in range(2):
            child = category.children.add(name=f"Aisle {top}.{mid}")
            leaves += [child, child.children.add(name=f"Shelf {top}.{mid}.0")]
    number = 0
    while req.ByteSize() < target_bytes:
        leaf = leaves[number % len(leaves)]
        leaf.products.append(reference.product(reference.FNV0, number, leaf.name))
        number += 1
    return req


def loads() -> dict[str, tuple[list[Any], list[Any]]]:
    """Request and expected reply messages of one call, for each load in challenge.toml."""
    user = pb.GetUserRequest(user_id=123_456_789, include_address=True)
    updates = [
        pb.StockUpdate(sequence=i, sku=f"SKU-{reference.mix(i) & 0xFFFFFFFF:08X}", warehouse=i % 16, delta=40 - i % 48)
        for i in range(STREAM_MESSAGES)
    ]
    small, large = catalog_request(16 * 1024), catalog_request(256 * 1024)
    return {
        "simple": ([user], [reference.get_user(user)]),
        "stream": (updates, reference.sync_stock(updates)),
        "large16": ([small], [reference.reprice_catalog(small)]),
        "large256": ([large], [reference.reprice_catalog(large)]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "generated")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    sizes = {}
    for name, (requests, replies) in loads().items():
        body = frame(requests)
        (args.out / f"{name}.bin").write_bytes(body)
        sizes[name] = {"messages": len(replies), "reply_bytes": len(frame(replies))}
        digest = hashlib.sha256(body).hexdigest()
        print(f"{name:<9} request {len(body):>7,} B  reply {sizes[name]['reply_bytes']:>7,} B  sha256 {digest}")
    (args.out / "sizes.json").write_text(json.dumps(sizes, indent=2) + "\n")


if __name__ == "__main__":
    main()
