import pandas as pd
from pandas.testing import assert_frame_equal, assert_series_equal

from datasources import cache

calls = {"n": 0}


@cache.cached(ttl_seconds=60)
def _expensive(x):
    calls["n"] += 1
    return {"x": x, "call": calls["n"]}


def test_function_runs_once_per_argument():
    cache.clear_cache()
    calls["n"] = 0
    assert _expensive(1) == _expensive(1)
    assert calls["n"] == 1
    _expensive(2)
    assert calls["n"] == 2


def test_dataframe_roundtrip():
    idx = pd.to_datetime(["2024-06-03", "2024-06-04"])
    df = pd.DataFrame({"Close": [115.0, 116.44], "Adj Close": [114.9, 116.3], "Volume": [100, 200]}, index=idx)
    key = cache.make_key("test.df", "NVDA")
    cache.cache_set(key, df, 60)
    assert_frame_equal(cache.cache_get(key), df, check_freq=False, check_names=False)


def test_series_roundtrip():
    s = pd.Series([1.5, 4.0, 10.0], index=pd.to_datetime(["2007-09-11", "2021-07-20", "2024-06-10"]),
                  name="Stock Splits")
    key = cache.make_key("test.series", "NVDA")
    cache.cache_set(key, s, 60)
    assert_series_equal(cache.cache_get(key), s, check_freq=False, check_names=False)


def test_expired_and_empty_are_misses():
    expired = cache.make_key("test.expired")
    cache.cache_set(expired, {"a": 1}, -1)          # already expired
    assert cache.cache_get(expired) is cache.MISS
    empty = cache.make_key("test.empty")
    cache.cache_set(empty, pd.DataFrame(), 60)      # empty results are never cached
    assert cache.cache_get(empty) is cache.MISS


def _raw(key):
    with cache._get_pool().connection() as conn:
        return conn.execute("SELECT value FROM market_cache WHERE key = %s", (key,)).fetchone()[0]


def test_values_stored_as_compressed_json_not_pickle():
    import base64
    import json
    import zlib

    key = cache.make_key("test.json")
    cache.cache_set(key, {"ticker": "NVDA", "price": 182.77}, 60)
    raw = _raw(key)
    assert raw.startswith(cache.ZPREFIX)
    text = zlib.decompress(base64.b64decode(raw[len(cache.ZPREFIX):])).decode()
    assert json.loads(text) == {"__type__": "json", "data": {"ticker": "NVDA", "price": 182.77}}


def test_reads_from_the_database_and_old_uncompressed_rows():
    idx = pd.to_datetime(["2024-06-03", "2024-06-04"])
    df = pd.DataFrame({"Close": [115.0, 116.44]}, index=idx)
    key = cache.make_key("test.db", "NVDA")
    cache.cache_set(key, df, 60)
    cache.clear_local()                               # a fresh instance: must come back from Postgres
    assert_frame_equal(cache.cache_get(key), df, check_freq=False, check_names=False)

    old = cache.make_key("test.legacy")               # written before compression existed
    with cache._get_pool().connection() as conn:
        conn.execute("INSERT INTO market_cache (key, value, expires_at, created_at) VALUES "
                     "(%s, %s, now() + interval '1 minute', now())",
                     (old, '{"__type__": "json", "data": {"a": 1}}'))
    cache.clear_local()
    assert cache.cache_get(old) == {"a": 1}


def test_memory_copy_saves_database_reads_and_cant_be_mutated():
    """Repeat reads come from memory (this is what keeps Neon's network transfer down)."""
    key = cache.make_key("test.local")
    cache.cache_set(key, {"prices": [1, 2, 3]}, 60)
    with cache._get_pool().connection() as conn:     # gone from Postgres, still served from memory
        conn.execute("DELETE FROM market_cache WHERE key = %s", (key,))
    got = cache.cache_get(key)
    assert got == {"prices": [1, 2, 3]}
    got["prices"].append(4)                           # a caller changing its copy...
    assert cache.cache_get(key) == {"prices": [1, 2, 3]}   # ...doesn't change the cache
    cache.clear_local()
    assert cache.cache_get(key) is cache.MISS


def test_memory_copy_expires_with_the_database_entry():
    """A 1-second quote isn't served from memory for 15 minutes: memory never outlives the TTL."""
    import time

    key = cache.make_key("test.short")
    cache.cache_set(key, {"q": 1}, 1)
    assert cache.cache_get(key) == {"q": 1}
    time.sleep(1.2)
    assert cache.cache_get(key) is cache.MISS