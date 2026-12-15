"""Publish the length of a Redis list to CloudWatch as a custom metric.

Runs on a schedule inside the VPC. It talks to Redis over TLS with a minimal RESP client, so the
package needs nothing beyond the boto3 that the Lambda runtime provides.
"""

from __future__ import annotations

import os
import socket
import ssl

import boto3

TIMEOUT_SECONDS = 5


def queue_length(host: str, port: int, queue: str, use_tls: bool = True) -> int:
    """Return LLEN for ``queue``. A missing key counts as an empty queue."""
    name = queue.encode()
    command = b"*2\r\n$4\r\nLLEN\r\n$%d\r\n%s\r\n" % (len(name), name)
    with socket.create_connection((host, port), timeout=TIMEOUT_SECONDS) as raw:
        if use_tls:
            context = ssl.create_default_context()
            with context.wrap_socket(raw, server_hostname=host) as tls:
                return _round_trip(tls, command)
        return _round_trip(raw, command)


def _round_trip(sock: socket.socket | ssl.SSLSocket, command: bytes) -> int:
    sock.sendall(command)
    reply = b""
    while not reply.endswith(b"\r\n"):
        chunk = sock.recv(256)
        if not chunk:
            raise ConnectionError("Redis closed the connection before replying")
        reply += chunk
    if not reply.startswith(b":"):
        # Error replies start with "-". Do not echo them, they can carry server details.
        raise RuntimeError("Unexpected Redis reply to LLEN")
    return int(reply[1:].strip())


def handler(event: object, context: object) -> dict[str, int]:  # noqa: ARG001
    """Lambda entry point. Failures raise, so the Lambda Errors metric counts them."""
    length = queue_length(
        os.environ["REDIS_HOST"],
        int(os.environ["REDIS_PORT"]),
        os.environ["QUEUE_NAME"],
        os.environ.get("REDIS_TLS", "true") == "true",
    )
    boto3.client("cloudwatch").put_metric_data(
        Namespace=os.environ["METRIC_NAMESPACE"],
        MetricData=[
            {
                "MetricName": os.environ["METRIC_NAME"],
                "Dimensions": [{"Name": "Queue", "Value": os.environ["QUEUE_NAME"]}],
                "Value": length,
                "Unit": "Count",
            }
        ],
    )
    return {"queue_length": length}
