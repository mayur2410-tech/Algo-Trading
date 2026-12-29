"""Fixed-window attempt limits in Redis. If Redis is down, attempts are refused."""

import hashlib
import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import RateLimited, ServiceUnavailable

logger = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def _key(scope: str, subject: str) -> str:
        return f"ratelimit:{scope}:{hashlib.sha256(subject.encode()).hexdigest()}"

    async def hit(self, scope: str, subject: str, *, limit: int, window_seconds: int) -> None:
        key = self._key(scope, subject)
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.set(key, 0, ex=window_seconds, nx=True)
                pipe.incr(key)
                pipe.ttl(key)
                _, count, ttl = await pipe.execute()
        except (RedisError, OSError) as exc:
            logger.error("rate_limiter_unavailable", extra={"reason": type(exc).__name__})
            raise ServiceUnavailable() from exc
        if count > limit:
            raise RateLimited(headers={"Retry-After": str(max(ttl, 1))})

    async def clear(self, scope: str, subject: str) -> None:
        try:
            await self._redis.delete(self._key(scope, subject))
        except (RedisError, OSError) as exc:
            logger.warning("rate_limit_clear_failed", extra={"reason": type(exc).__name__})
