from __future__ import annotations

import functools
import os
import sys
from collections.abc import Callable, Iterable
from typing import Any

try:
    import ssl
except ImportError:
    ssl = None

LOADS = {
    "load_cert_chain": ("certfile", "keyfile"),
    "load_verify_locations": ("cafile", "capath"),
}


def audit_certificates() -> None:
    if ssl is not None:
        for name, parameters in LOADS.items():
            setattr(ssl.SSLContext, name, _audited(getattr(ssl.SSLContext, name), parameters))
        ssl.SSLContext.set_default_verify_paths = _defaults(ssl.SSLContext.set_default_verify_paths)


def _announce(paths: Iterable[Any]) -> None:
    for path in filter(None, paths):
        sys.audit("os.listdir" if os.path.isdir(path) else "open", path, "r", 0)


def _defaults(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def load(self: Any) -> Any:
        _announce([os.environ.get("SSL_CERT_FILE"), *os.environ.get("SSL_CERT_DIR", "").split(os.pathsep)])
        return original(self)

    return load


def _audited(original: Callable[..., Any], parameters: tuple[str, ...]) -> Callable[..., Any]:
    """
    Args:
        original: a method of `ssl.SSLContext` whose files OpenSSL opens
            itself, without an audit event.
        parameters: the names of its first parameters, which take a path each.

    Returns:
        A wrapper raising `open` for every file and `os.listdir` for every
        directory a call names before it runs.
    """

    @functools.wraps(original)
    def load(self: Any, *args: Any, **kwargs: Any) -> Any:
        _announce((*args[: len(parameters)], *map(kwargs.get, parameters)))
        return original(self, *args, **kwargs)

    return load
