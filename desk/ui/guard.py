"""The dashboard shows private data, so it must only listen on this Mac."""
from __future__ import annotations

LOCAL_ADDRESSES = ("127.0.0.1", "localhost")


def is_local_address(addr: str | None) -> bool:
    return addr in LOCAL_ADDRESSES
