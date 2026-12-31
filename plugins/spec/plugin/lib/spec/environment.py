"""An invocation's environment, including nested store and proof reads."""

import contextlib
import os
from contextvars import ContextVar
from typing import Iterator, Mapping, Optional

_active: ContextVar[Optional[Mapping[str, str]]] = ContextVar("spec_environment", default=None)


def current() -> Mapping[str, str]:
    active = _active.get()
    return os.environ if active is None else active


@contextlib.contextmanager
def using(env: Optional[Mapping[str, str]]) -> Iterator[Mapping[str, str]]:
    values = current() if env is None else env
    token = _active.set(values)
    try:
        yield values
    finally:
        _active.reset(token)
