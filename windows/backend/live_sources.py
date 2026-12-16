"""The worker may contact only two fixed HTTPS endpoints. Search hits are never fetched."""

import hashlib
import ipaddress
import json
import os
import socket
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from backend.config import settings

WEATHER = "https://api.open-meteo.com/v1/forecast"
SEARCH = "https://api.tavily.com/search"


class SourceIssue(Exception):
    """A safe code that can be surfaced to an operator."""


def public_address(value):
    return ipaddress.ip_address(value).is_global


def read_json(endpoint, limit_seconds, *, params=None, body=None, headers=None):
    if endpoint not in (WEATHER, SEARCH):
        raise SourceIssue("unapproved_destination")
    deadline = time.monotonic() + min(8, limit_seconds)
    hostname = urlsplit(endpoint).hostname
    try:
        addresses = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
        if not addresses or any(not public_address(a[4][0]) for a in addresses):
            raise SourceIssue("unapproved_destination")
        with (
            httpx.Client(
                trust_env=False,
                timeout=min(8, max(0.1, limit_seconds)),
                follow_redirects=False,
            ) as client,
            client.stream(
                "GET" if body is None else "POST",
                endpoint,
                params=params,
                json=body,
                headers=headers,
            ) as r,
        ):
            r.raise_for_status()
            transport = r.extensions.get("network_stream")
            peer = transport.get_extra_info("server_addr") if transport else None
            if not peer or not public_address(peer[0]):
                raise SourceIssue("unverified_peer")
            data = bytearray()
            for block in r.iter_bytes(16384):
                if time.monotonic() >= deadline:
                    raise SourceIssue("provider_timeout")
                data.extend(block)
                if len(data) > 512 * 1024:
                    raise SourceIssue("response_too_large")
            parsed = json.loads(data)
            if not isinstance(parsed, dict):
                raise SourceIssue("invalid_provider_response")
            return parsed, str(r.url), hashlib.sha256(data).hexdigest()
    except (OSError, httpx.HTTPError, ValueError) as exc:
        raise SourceIssue("provider_unavailable") from exc


def safe_reference(value):
    try:
        url = urlsplit(value)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.port not in (None, 443)
        ):
            return False
        if url.hostname in ("localhost",) or url.hostname.endswith(
            (".local", ".localhost", ".internal")
        ):
            return False
        try:
            return public_address(url.hostname)
        except ValueError:
            return "." in url.hostname
    except (ValueError, TypeError):
        return False


def fetch(tool, argument, remaining, *, capture=None):
    cfg = settings()
    if cfg.offline_mode:
        raise SourceIssue("offline_mode")
    now = datetime.now(UTC)
    if tool == "weather":
        params = {
            **argument,
            "current": "temperature_2m",
            "temperature_unit": "celsius",
            "timezone": "UTC",
        }
        data, url, digest = read_json(WEATHER, remaining, params=params)
        if capture is not None:
            capture.update(data)
        try:
            temp = float(data["current"]["temperature_2m"])
            stamp = datetime.fromisoformat(data["current"]["time"]).replace(tzinfo=UTC)
            if (
                not -110 <= temp <= 70
                or data["current_units"]["temperature_2m"] != "°C"
            ):
                raise ValueError()
        except (TypeError, ValueError, KeyError) as exc:
            raise SourceIssue("invalid_weather_response") from exc
        return {
            "kind": "weather",
            "title": "Open-Meteo temperature",
            "url": url,
            "retrieved_at": now.isoformat(),
            "published_at": stamp.isoformat(),
            "freshness": "stale"
            if abs((now - stamp).total_seconds()) > 5400
            else "live",
            "excerpt": f"{temp:g} °C at {stamp:%Y-%m-%d %H:%M} UTC",
            "source_hash": digest,
            "locator": {"field": "current.temperature_2m", "unit": "°C", **argument},
        }
    if tool != "web":
        raise SourceIssue("unapproved_tool")
    key = cfg.tavily_api_key.get_secret_value()
    if not key:
        raise SourceIssue("missing_tavily_key")
    data, url, digest = read_json(
        SEARCH,
        remaining,
        body={
            "query": argument["query"],
            "max_results": 3,
            "search_depth": "basic",
            "include_answer": False,
            "include_raw_content": False,
        },
        headers={"Authorization": "Bearer " + key},
    )
    if capture is not None:
        capture.update(data)
    if not isinstance(data.get("results"), list):
        raise SourceIssue("invalid_provider_response")
    for index, hit in enumerate(data["results"][:3]):
        if not isinstance(hit, dict) or not safe_reference(hit.get("url", "")):
            continue
        body = hit.get("content")
        if not isinstance(body, str) or not body.strip():
            continue
        return {
            "kind": "web",
            "title": str(hit.get("title") or "Search result")[:200],
            "url": hit["url"][:2048],
            "excerpt": body.strip()[:1500],
            "published_at": hit.get("published_date"),
            "retrieved_at": now.isoformat(),
            "source_hash": digest,
            "freshness": "live",
            "locator": {"result": index + 1},
        }
    raise SourceIssue("no_search_results")


def adapter():
    if os.environ.get("NEXUS_TEST_REPLAY") == "1" and os.environ.get(
        "NEXUS_PROFILE", ""
    ).startswith(
        ("research-check-", "pg-check-", "ops-check-", "restore-check-", "bench-")
    ):
        from tests.replay_sources import fetch_replay

        return "replay", fetch_replay
    return "online", fetch
