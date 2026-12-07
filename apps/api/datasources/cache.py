"""Shared cache for PUBLIC market data, stored in Postgres (table market_cache).

Why Postgres: Cloud Run's disk is temporary and several instances may run at once; one shared table
means a fetch serves every instance and every user. Values are JSON, never pickle (loading a pickle
can execute code). Keys come only from function names and public arguments (tickers, dates), so no
user data is ever cached here. If the database is unreachable, functions just run uncached.

Each instance also keeps recently read values in memory for up to LOCAL_TTL seconds. Without that, every
portfolio calculation re-read every ticker's full price history (back to 2005, ~0.7 MB each) from Postgres,
which used up Neon's 5 GB monthly network allowance in four days (Dec 2026). Values are stored compressed."""
from __future__ import annotations

import base64
import copy
import functools
import hashlib
import io
import json
import logging
import os
import random
import threading
import time
import zlib
from collections import OrderedDict
from typing import Any, Callable

import pandas as pd
from psycopg_pool import ConnectionPool

import core.config  # noqa: F401  (loads apps/api/.env)

log = logging.getLogger(__name__)
MISS = object()  # sentinel: "not in cache" (None can be a real cached value)

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()

LOCAL_TTL = 15 * 60          # seconds a value may be served from this instance's memory
LOCAL_MAX = 256              # entries kept in memory (oldest dropped first)
_local: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_local_lock = threading.Lock()
ZPREFIX = "z1:"              # compressed value marker; older rows are plain JSON and still read fine


def _remember(key: str, value: Any, seconds: float) -> None:
    if seconds <= 0:
        return
    with _local_lock:
        _local[key] = (time.monotonic() + min(seconds, LOCAL_TTL), value)
        _local.move_to_end(key)
        while len(_local) > LOCAL_MAX:
            _local.popitem(last=False)


def _recall(key: str) -> Any:
    with _local_lock:
        hit = _local.get(key)
        if hit is None:
            return MISS
        if hit[0] <= time.monotonic():
            del _local[key]
            return MISS
        _local.move_to_end(key)
        value = hit[1]
    # A copy, so a caller that changes what it got can't change what the next caller gets.
    return value.copy() if isinstance(value, (pd.DataFrame, pd.Series)) else copy.deepcopy(value)


def clear_local() -> None:
    with _local_lock:
        _local.clear()


def _dsn() -> str:
    url = os.getenv("DATABASE_URL", "postgresql://foxhood:foxhood@localhost:5432/foxhood")
    return url.replace("postgresql+psycopg://", "postgresql://", 1)  # plain psycopg wants no driver suffix


def _get_pool() -> ConnectionPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(_dsn(), min_size=0, max_size=4, timeout=5, open=True)
        return _pool


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, (pd.DataFrame, pd.Series)):
        return value.empty
    if isinstance(value, (list, dict, tuple)):
        return len(value) == 0
    return False


def _encode(value: Any) -> str:
    if isinstance(value, pd.DataFrame):
        text = json.dumps({"__type__": "df", "data": value.to_json(orient="split", date_format="iso")})
    elif isinstance(value, pd.Series):
        text = json.dumps({"__type__": "series", "name": value.name,
                           "data": value.to_json(orient="split", date_format="iso")})
    else:
        text = json.dumps({"__type__": "json", "data": value}, default=str)
    return ZPREFIX + base64.b64encode(zlib.compress(text.encode(), 6)).decode("ascii")


def _decode(text: str) -> Any:
    if text.startswith(ZPREFIX):
        text = zlib.decompress(base64.b64decode(text[len(ZPREFIX):])).decode()
    obj = json.loads(text)
    if obj["__type__"] == "df":
        return pd.read_json(io.StringIO(obj["data"]), orient="split")
    if obj["__type__"] == "series":
        s = pd.read_json(io.StringIO(obj["data"]), orient="split", typ="series")
        s.name = obj["name"]
        return s
    return obj["data"]


def make_key(namespace: str, *parts: Any) -> str:
    return hashlib.sha256((namespace + "|" + "|".join(repr(p) for p in parts)).encode()).hexdigest()


def cache_get(key: str) -> Any:
    """The cached value, or MISS (absent, expired, unreadable, or database down)."""
    local = _recall(key)
    if local is not MISS:
        return local
    try:
        with _get_pool().connection() as conn:
            row = conn.execute("SELECT value, EXTRACT(EPOCH FROM expires_at - now()) FROM market_cache "
                               "WHERE key = %s AND expires_at > now()", (key,)).fetchone()
    except Exception:
        log.warning("Cache read failed; continuing uncached", exc_info=True)
        return MISS
    if row is None:
        return MISS
    try:
        value = _decode(row[0])
    except Exception:
        log.warning("Unreadable cache entry %s; ignoring it", key[:12])
        return MISS
    _remember(key, value, float(row[1]))
    return _recall(key) if float(row[1]) > 0 else value


def cache_set(key: str, value: Any, ttl_seconds: float) -> None:
    """Store a value (empty results are skipped, so a transient failure doesn't stick)."""
    if _is_empty(value):
        return
    _remember(key, value, ttl_seconds)
    try:
        text = _encode(value)
        with _get_pool().connection() as conn:
            conn.execute(
                "INSERT INTO market_cache (key, value, expires_at, created_at) "
                "VALUES (%s, %s, now() + make_interval(secs => %s), now()) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, "
                "expires_at = EXCLUDED.expires_at, created_at = EXCLUDED.created_at",
                (key, text, float(ttl_seconds)),
            )
            if random.random() < 0.01:  # occasional cleanup of long-expired rows
                conn.execute("DELETE FROM market_cache WHERE expires_at < now() - interval '1 day'")
    except Exception:
        log.warning("Cache write failed; continuing", exc_info=True)


def cached(ttl_seconds: int) -> Callable:
    """Cache a function's result for ttl_seconds, keyed on its (public) arguments."""
    def decorator(fn: Callable) -> Callable:
        namespace = f"{fn.__module__}.{fn.__qualname__}"

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            key = make_key(namespace, args, sorted(kwargs.items()))
            hit = cache_get(key)
            if hit is not MISS:
                return hit
            result = fn(*args, **kwargs)
            cache_set(key, result, ttl_seconds)
            return result
        return wrapper
    return decorator


def clear_cache() -> None:
    clear_local()
    with _get_pool().connection() as conn:
        conn.execute("DELETE FROM market_cache")