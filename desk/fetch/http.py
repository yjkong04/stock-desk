"""The one thing the fetchers need from an HTTP client: a `get` method.

Each fetcher takes `session=requests` so tests can pass a fake instead of making real calls. The
`requests` module, a `requests.Session` and the tests' FakeSession are unrelated types, but all
have a matching `get`, so all satisfy this Protocol ("duck typing" that a type checker can verify).
"""
from __future__ import annotations

from typing import Any, Protocol


class HttpGetter(Protocol):
    def get(self, url: str, params: Any = None, *, headers: Any = None, timeout: Any = None) -> Any: ...
