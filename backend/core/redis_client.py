import asyncio
import logging
import time
from typing import List, Optional
import redis.asyncio as redis
from ..config import settings

logger = logging.getLogger(__name__)


class ResilientRedisClient:
    """
    Centralized async Redis wrapper that never crashes core shopping flows
    when Redis is unavailable, slow, or restarted.
    """

    def __init__(self, url: str, enabled: bool = True, timeout: float = 0.5):
        self.url = url
        self.enabled = enabled
        self.timeout = timeout
        self._client: Optional[redis.Redis] = None
        self._last_failure_at: float = 0.0
        self._cooldown_seconds: float = 15.0  # avoid hammering a dead Redis server

    def _get_client(self) -> Optional[redis.Redis]:
        if not self.enabled:
            return None
        if self._client is None:
            try:
                self._client = redis.from_url(
                    self.url,
                    decode_responses=True,
                    socket_connect_timeout=self.timeout,
                    socket_timeout=self.timeout,
                    retry_on_timeout=False,
                )
            except Exception as exc:
                logger.warning("Failed to initialize Redis client: %s", exc)
                self._last_failure_at = time.monotonic()
                return None
        return self._client

    def _in_cooldown(self) -> bool:
        if self._last_failure_at == 0.0:
            return False
        return (time.monotonic() - self._last_failure_at) < self._cooldown_seconds

    def _mark_failure(self, exc: Exception) -> None:
        if not self._in_cooldown():
            logger.warning("Redis unavailable (falling back gracefully): %s", exc)
        self._last_failure_at = time.monotonic()

    def _mark_success(self) -> None:
        self._last_failure_at = 0.0

    async def ping(self) -> bool:
        client = self._get_client()
        if not client:
            return False
        try:
            res = await asyncio.wait_for(client.ping(), timeout=self.timeout)
            if res:
                self._mark_success()
            return bool(res)
        except Exception as exc:
            self._mark_failure(exc)
            return False

    async def get(self, key: str) -> Optional[str]:
        if self._in_cooldown():
            return None
        client = self._get_client()
        if not client:
            return None
        try:
            val = await asyncio.wait_for(client.get(key), timeout=self.timeout)
            self._mark_success()
            return val
        except Exception as exc:
            self._mark_failure(exc)
            return None

    async def set(self, key: str, value: str, ex: int = 300) -> bool:
        if self._in_cooldown():
            return False
        client = self._get_client()
        if not client:
            return False
        try:
            await asyncio.wait_for(client.set(key, value, ex=ex), timeout=self.timeout)
            self._mark_success()
            return True
        except Exception as exc:
            self._mark_failure(exc)
            return False

    async def delete(self, *keys: str) -> int:
        if self._in_cooldown() or not keys:
            return 0
        client = self._get_client()
        if not client:
            return 0
        try:
            deleted = await asyncio.wait_for(client.delete(*keys), timeout=self.timeout)
            self._mark_success()
            return int(deleted)
        except Exception as exc:
            self._mark_failure(exc)
            return 0

    async def mget(self, keys: List[str]) -> List[Optional[str]]:
        if self._in_cooldown() or not keys:
            return [None] * len(keys)
        client = self._get_client()
        if not client:
            return [None] * len(keys)
        try:
            vals = await asyncio.wait_for(client.mget(keys), timeout=self.timeout)
            self._mark_success()
            return list(vals)
        except Exception as exc:
            self._mark_failure(exc)
            return [None] * len(keys)

    async def incr(self, key: str, ttl_seconds: Optional[int] = None) -> Optional[int]:
        if self._in_cooldown():
            return None
        client = self._get_client()
        if not client:
            return None
        try:
            val = await asyncio.wait_for(client.incr(key), timeout=self.timeout)
            if ttl_seconds and val == 1:
                await asyncio.wait_for(client.expire(key, ttl_seconds), timeout=self.timeout)
            self._mark_success()
            return int(val)
        except Exception as exc:
            self._mark_failure(exc)
            return None

    async def lpush_trim(self, key: str, value: str, max_len: int = 20, ttl_seconds: int = 86400 * 7) -> bool:
        if self._in_cooldown():
            return False
        client = self._get_client()
        if not client:
            return False
        try:
            await asyncio.wait_for(client.lpush(key, value), timeout=self.timeout)
            await asyncio.wait_for(client.ltrim(key, 0, max_len - 1), timeout=self.timeout)
            await asyncio.wait_for(client.expire(key, ttl_seconds), timeout=self.timeout)
            self._mark_success()
            return True
        except Exception as exc:
            self._mark_failure(exc)
            return False

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:
                pass
            self._client = None


redis_client = ResilientRedisClient(
    url=settings.REDIS_URL,
    enabled=settings.REDIS_ENABLED,
    timeout=settings.REDIS_TIMEOUT_SECONDS,
)
