"""Loads the messages from proto/shop.proto. Nothing is generated on disk."""

import sys
from pathlib import Path

import grpc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "proto"))
pb = grpc.protos("shop.proto")

SERVICE = "arena.shop.v1.Shop"
