from __future__ import annotations

import pytest

from src.ui.widgets.async_image import LruCache, cache_key


class TestCacheKey:
    def test_basic_missing_file_uses_zero_mtime(self):
        assert cache_key('/a/b.png', 148) == '/a/b.png|148|0.0'

    def test_explicit_mtime_is_embedded(self):
        assert cache_key('/a/b.png', 148, mtime=123.5) == '/a/b.png|148|123.5'

    def test_different_sizes_differ(self):
        assert cache_key('/x.png', 100, mtime=1.0) != cache_key('/x.png', 200, mtime=1.0)

    def test_different_paths_differ(self):
        assert cache_key('/a.png', 100) != cache_key('/b.png', 100)

    def test_different_mtime_invalidates(self):
        """Rewriting a file in place must change its key."""
        assert cache_key('/x.png', 100, mtime=1.0) != cache_key('/x.png', 100, mtime=2.0)


class TestLruCacheBasics:
    def test_empty_get_returns_none(self):
        c = LruCache(4)
        assert c.get('missing') is None
        assert len(c) == 0

    def test_put_and_get(self):
        c = LruCache(4)
        c.put('a', 1)
        assert c.get('a') == 1
        assert len(c) == 1

    def test_contains(self):
        c = LruCache(4)
        c.put('a', 1)
        assert 'a' in c
        assert 'b' not in c

    def test_overwrite(self):
        c = LruCache(4)
        c.put('a', 1)
        c.put('a', 2)
        assert c.get('a') == 2
        assert len(c) == 1

    def test_clear(self):
        c = LruCache(4)
        c.put('a', 1)
        c.clear()
        assert len(c) == 0
        assert c.get('a') is None


class TestLruCacheEviction:
    def test_evicts_oldest_when_full(self):
        c = LruCache(2)
        c.put('a', 1)
        c.put('b', 2)
        c.put('c', 3)  # 'a' is LRU -> evicted
        assert 'a' not in c
        assert 'b' in c
        assert 'c' in c
        assert len(c) == 2

    def test_get_promotes_to_recent(self):
        c = LruCache(2)
        c.put('a', 1)
        c.put('b', 2)
        c.get('a')  # touch 'a' -> now 'b' is LRU
        c.put('c', 3)  # evict 'b'
        assert 'a' in c
        assert 'b' not in c
        assert 'c' in c

    def test_overwrite_does_not_inflate_count(self):
        c = LruCache(2)
        c.put('a', 1)
        c.put('b', 2)
        c.put('a', 99)  # overwrite existing, not a new entry
        assert len(c) == 2
        assert c.get('a') == 99

    def test_overwrite_promotes_recency(self):
        c = LruCache(2)
        c.put('a', 1)
        c.put('b', 2)
        c.put('a', 99)  # 'a' now most recent -> 'b' is LRU
        c.put('c', 3)
        assert 'a' in c
        assert 'b' not in c

    def test_capacity_one(self):
        c = LruCache(1)
        c.put('a', 1)
        c.put('b', 2)
        assert 'a' not in c
        assert c.get('b') == 2


class TestLruCacheValidation:
    def test_zero_capacity_raises(self):
        with pytest.raises(ValueError):
            LruCache(0)

    def test_negative_capacity_raises(self):
        with pytest.raises(ValueError):
            LruCache(-3)


class TestAsyncImageLoaderImport:
    def test_class_importable(self):
        from src.ui.widgets.async_image import AsyncImageLoader
        assert AsyncImageLoader is not None
