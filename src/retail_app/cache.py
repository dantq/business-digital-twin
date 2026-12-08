"""Thread-safe Sharded LRU Cache, Singleflight stampede protection, and Circuit Breaker for HA."""
from collections import OrderedDict
import threading
import time


class _Shard:
    """Single lock-striped LRU+TTL partition."""

    def __init__(self, capacity: int):
        self.capacity = max(1, capacity)
        self.lock = threading.RLock()
        self.entries: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.evictions_lru = 0
        self.evictions_ttl = 0


class ShardedLRUCache:
    """O(1) thread-safe LRU cache with TTL expiration and lock striping.

    Divides keyspace across `num_shards` independent locks to minimize lock
    contention under concurrent read/write workloads.
    """

    def __init__(self, capacity: int = 256, ttl_seconds: float = 300.0, num_shards: int = 16):
        if capacity < 1:
            raise ValueError('capacity must be >= 1')
        if ttl_seconds <= 0:
            raise ValueError('ttl_seconds must be > 0')
        if num_shards < 1:
            raise ValueError('num_shards must be >= 1')
        self.capacity = capacity
        self.ttl_seconds = float(ttl_seconds)
        self.num_shards = min(num_shards, capacity)
        per_shard = max(1, (capacity + self.num_shards - 1) // self.num_shards)
        self._shards = [_Shard(per_shard) for _ in range(self.num_shards)]

    def _shard_for(self, key: str) -> _Shard:
        return self._shards[hash(key) % self.num_shards]

    def get(self, key: str, now: float | None = None):
        """Return cached value or None if missing/expired (O(1))."""
        ts = time.monotonic() if now is None else now
        shard = self._shard_for(key)
        with shard.lock:
            item = shard.entries.get(key)
            if item is None:
                shard.misses += 1
                return None
            expires_at, value = item
            if ts >= expires_at:
                del shard.entries[key]
                shard.evictions_ttl += 1
                shard.misses += 1
                return None
            shard.entries.move_to_end(key, last=True)
            shard.hits += 1
            return value

    def set(self, key: str, value: object, ttl_seconds: float | None = None, now: float | None = None) -> None:
        """Insert or update key; evict least-recently-used if shard is full (O(1))."""
        ts = time.monotonic() if now is None else now
        ttl = self.ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        shard = self._shard_for(key)
        with shard.lock:
            if key in shard.entries:
                shard.entries[key] = (ts + ttl, value)
                shard.entries.move_to_end(key, last=True)
                return
            # Purge expired entries before LRU eviction to preserve hot valid keys.
            expired = [k for k, (exp, _) in shard.entries.items() if ts >= exp]
            for k in expired:
                del shard.entries[k]
                shard.evictions_ttl += 1
            while len(shard.entries) >= shard.capacity:
                shard.entries.popitem(last=False)
                shard.evictions_lru += 1
            shard.entries[key] = (ts + ttl, value)

    def invalidate(self, key: str | None = None) -> None:
        """Invalidate a single key or clear all shards."""
        if key is not None:
            shard = self._shard_for(key)
            with shard.lock:
                shard.entries.pop(key, None)
            return
        for shard in self._shards:
            with shard.lock:
                shard.entries.clear()

    def keys(self, now: float | None = None) -> list[str]:
        """Return currently live keys for diagnostics and session listing."""
        ts = time.monotonic() if now is None else now
        keys: list[str] = []
        for shard in self._shards:
            with shard.lock:
                expired = [key for key, (expires_at, _) in shard.entries.items() if ts >= expires_at]
                for key in expired:
                    del shard.entries[key]
                keys.extend(shard.entries.keys())
        return sorted(keys)

    def stats(self) -> dict:
        """Aggregate cache telemetry across all shards."""
        hits = misses = ev_lru = ev_ttl = size = 0
        for shard in self._shards:
            with shard.lock:
                hits += shard.hits
                misses += shard.misses
                ev_lru += shard.evictions_lru
                ev_ttl += shard.evictions_ttl
                size += len(shard.entries)
        total = hits + misses
        return dict(
            size=size,
            capacity=self.capacity,
            num_shards=self.num_shards,
            ttl_seconds=self.ttl_seconds,
            hits=hits,
            misses=misses,
            hit_rate=round(hits / total, 4) if total else 0.0,
            evictions_lru=ev_lru,
            evictions_ttl=ev_ttl,
        )


class _Flight:
    """In-progress loader state for Singleflight coalescing."""

    def __init__(self):
        self.event = threading.Event()
        self.value = None
        self.error: BaseException | None = None


class Singleflight:
    """Coalesce concurrent calls for the same key to prevent cache stampedes."""

    def __init__(self):
        self._lock = threading.Lock()
        self._flights: dict[str, _Flight] = {}
        self.coalesced = 0

    def do(self, key: str, fn):
        with self._lock:
            flight = self._flights.get(key)
            if flight is not None:
                self.coalesced += 1
                is_leader = False
            else:
                flight = _Flight()
                self._flights[key] = flight
                is_leader = True

        if not is_leader:
            flight.event.wait()
            if flight.error is not None:
                raise flight.error
            return flight.value

        try:
            flight.value = fn()
            return flight.value
        except BaseException as exc:
            flight.error = exc
            raise
        finally:
            with self._lock:
                self._flights.pop(key, None)
                flight.event.set()


class CircuitBreaker:
    """Three-state Circuit Breaker (CLOSED -> OPEN -> HALF_OPEN) for HA failover."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 30.0):
        self.failure_threshold = max(1, failure_threshold)
        self.recovery_timeout = float(recovery_timeout)
        self._lock = threading.Lock()
        self._state = 'CLOSED'
        self._failures = 0
        self._opened_at = 0.0
        self.failovers = 0

    @property
    def state(self) -> str:
        with self._lock:
            if self._state == 'OPEN' and (time.monotonic() - self._opened_at) >= self.recovery_timeout:
                self._state = 'HALF_OPEN'
            return self._state

    def allow_request(self) -> bool:
        st = self.state
        if st == 'OPEN':
            with self._lock:
                self.failovers += 1
            return False
        return True

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = 'CLOSED'

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold or self._state == 'HALF_OPEN':
                self._state = 'OPEN'
                self._opened_at = time.monotonic()

    def stats(self) -> dict:
        return dict(
            state=self.state,
            failures=self._failures,
            failure_threshold=self.failure_threshold,
            recovery_timeout=self.recovery_timeout,
            failovers=self.failovers,
        )
