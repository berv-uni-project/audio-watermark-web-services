"""In-process request metrics in Prometheus text format (Requirement 15.1).

Tracks request count, latency and error count per method, route template and status code, so
the error rate is ``errors / requests``. Counters live in the process: with several API tasks
each one reports its own totals and the scraper sums them. Labels use the route template
(``/jobs/{job_id}``), never the raw path, so label cardinality stays bounded.
"""

from __future__ import annotations

import threading
from collections import defaultdict

#: Upper bounds of the latency histogram buckets, in seconds.
LATENCY_BUCKETS: tuple[float, ...] = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

_UNMATCHED = "unmatched"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class Metrics:
    """Thread-safe request counters and a latency histogram."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._latency_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._latency_count: dict[tuple[str, str], int] = defaultdict(int)
        self._latency_buckets: dict[tuple[str, str], list[int]] = {}
        self._redis_failures = 0

    def observe(self, method: str, route: str | None, status: int, seconds: float) -> None:
        """Record one finished request."""
        route = route or _UNMATCHED
        with self._lock:
            self._requests[(method, route, status)] += 1
            series = (method, route)
            self._latency_sum[series] += seconds
            self._latency_count[series] += 1
            buckets = self._latency_buckets.setdefault(series, [0] * len(LATENCY_BUCKETS))
            for index, bound in enumerate(LATENCY_BUCKETS):
                if seconds <= bound:
                    buckets[index] += 1

    def count_rate_limit_backend_failure(self) -> None:
        """Record that the rate limiter could not reach Redis and let the request through."""
        with self._lock:
            self._redis_failures += 1

    def render(self) -> str:
        """Return all metrics in the Prometheus text exposition format."""
        lines: list[str] = []
        with self._lock:
            lines += [
                "# HELP http_requests_total Requests handled.",
                "# TYPE http_requests_total counter",
            ]
            for (method, route, status), value in sorted(self._requests.items()):
                labels = f'method="{_escape(method)}",route="{_escape(route)}",status="{status}"'
                lines.append(f"http_requests_total{{{labels}}} {value}")

            lines += [
                "# HELP http_request_errors_total Requests that ended with a 5xx status.",
                "# TYPE http_request_errors_total counter",
            ]
            errors: dict[tuple[str, str], int] = defaultdict(int)
            for (method, route, status), value in self._requests.items():
                if status >= 500:  # noqa: PLR2004
                    errors[(method, route)] += value
            for (method, route), value in sorted(errors.items()):
                labels = f'method="{_escape(method)}",route="{_escape(route)}"'
                lines.append(f"http_request_errors_total{{{labels}}} {value}")

            lines += [
                "# HELP http_request_duration_seconds Request latency.",
                "# TYPE http_request_duration_seconds histogram",
            ]
            for series in sorted(self._latency_count):
                method, route = series
                base = f'method="{_escape(method)}",route="{_escape(route)}"'
                for bound, cumulative in zip(
                    LATENCY_BUCKETS, self._latency_buckets[series], strict=True
                ):
                    lines.append(
                        f'http_request_duration_seconds_bucket{{{base},le="{bound}"}} {cumulative}'
                    )
                count = self._latency_count[series]
                lines.append(f'http_request_duration_seconds_bucket{{{base},le="+Inf"}} {count}')
                total = self._latency_sum[series]
                lines.append(f"http_request_duration_seconds_sum{{{base}}} {total}")
                lines.append(f"http_request_duration_seconds_count{{{base}}} {count}")

            lines += [
                "# HELP rate_limit_backend_failures_total Requests allowed because Redis failed.",
                "# TYPE rate_limit_backend_failures_total counter",
                f"rate_limit_backend_failures_total {self._redis_failures}",
            ]
        return "\n".join(lines) + "\n"
