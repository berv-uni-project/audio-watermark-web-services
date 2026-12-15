"""Worker health check (Requirement 2.3).

``python -m worker.health`` exits 0 while the broker (Redis_Service) answers a PING and 1
otherwise. It reads only ``REDIS_URL``, so it works as a container health check without the full
Worker configuration. It never prints the URL, which can hold a password.
"""

from __future__ import annotations

import os
import sys

import redis

#: Seconds to wait for the connection and for the answer.
TIMEOUT_SECONDS = 3.0


def broker_is_reachable(redis_url: str, timeout: float = TIMEOUT_SECONDS) -> bool:
    """True when the Redis server at ``redis_url`` answers PING within ``timeout`` seconds."""
    client = redis.Redis.from_url(redis_url, socket_connect_timeout=timeout, socket_timeout=timeout)
    try:
        return bool(client.ping())
    except (redis.exceptions.RedisError, OSError):
        return False
    finally:
        client.close()


def main() -> int:
    """Exit code of the health check: 0 healthy, 1 unhealthy."""
    redis_url = os.environ.get("REDIS_URL", "")
    if not redis_url:
        print("unhealthy: REDIS_URL is not set", file=sys.stderr)
        return 1
    try:
        healthy = broker_is_reachable(redis_url)
    except ValueError:
        print("unhealthy: REDIS_URL is malformed", file=sys.stderr)
        return 1
    if not healthy:
        print("unhealthy: broker did not answer PING", file=sys.stderr)
        return 1
    print("healthy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
