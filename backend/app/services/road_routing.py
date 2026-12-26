"""Shared road plan validation, request deduplication, cache and OSRM adapter."""
import asyncio
from collections import Counter, OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import math
import time
from urllib.parse import urlsplit

import httpx

class _HideRouteURLs(logging.Filter):
    def filter(self, record):
        # HTTPX logs the entire request URL at INFO. OSRM embeds both GPS fixes.
        return "/route/v1/" not in record.getMessage()


logging.getLogger("httpx").addFilter(_HideRouteURLs())

MAX_SNAP_M = 100
MAX_POINTS = 15000
MAX_BYTES = 1_500_000
FRESH_SECONDS = 60
REFRESH_COOLDOWN = 30


class Unavailable(Exception):
    """The argument is a public reason code, never an upstream exception."""


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise Unavailable("invalid_response")
    return value


@dataclass(frozen=True)
class Point:
    latitude: float
    longitude: float

    def __post_init__(self):
        if not (-90 <= number(self.latitude) <= 90 and -180 <= number(self.longitude) <= 180):
            raise Unavailable("invalid_coordinates")

    @classmethod
    def from_geojson(cls, pair):
        if not isinstance(pair, list) or len(pair) != 2:
            raise Unavailable("invalid_response")
        try:
            return cls(pair[1], pair[0])
        except Unavailable:
            raise Unavailable("invalid_response") from None

    def osrm(self):
        return f"{self.longitude:.7f},{self.latitude:.7f}"

    def separation(self, other):
        # Only a snap integrity check. Never used as route length or travel time.
        lat, lat2 = map(math.radians, (self.latitude, other.latitude))
        dlon = math.radians(other.longitude - self.longitude)
        a = math.sin((lat2 - lat) / 2) ** 2 + math.cos(lat) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        return 12_742_000 * math.asin(math.sqrt(min(1, a)))


def parse_plan(payload, source, destination):
    if not isinstance(payload, dict):
        raise Unavailable("invalid_response")
    if payload.get("code") in ("NoRoute", "NoSegment"):
        raise Unavailable("no_route")
    if payload.get("code") != "Ok":
        raise Unavailable("invalid_response")
    try:
        routes, waypoints = payload["routes"], payload["waypoints"]
        if not isinstance(routes, list) or not isinstance(waypoints, list) or len(waypoints) != 2:
            raise Unavailable("invalid_response")
        route = routes[0]
        return validated_plan(route["geometry"], route["distance"], route["duration"],
                              source, destination, waypoints)
    except (KeyError, IndexError, TypeError, OverflowError):
        raise Unavailable("invalid_response") from None


def validated_plan(geometry, meters, seconds, source, destination, waypoints=None):
    try:
        meters, seconds = number(meters), number(seconds)
        coords = geometry["coordinates"]
        if (meters < 0 or seconds < 0 or geometry["type"] != "LineString"
                or not isinstance(coords, list) or not 2 <= len(coords) <= MAX_POINTS):
            raise Unavailable("invalid_response")
        points = [Point.from_geojson(pair) for pair in coords]
        for i, (original, endpoint) in enumerate(zip((source, destination), (points[0], points[-1]))):
            if original.separation(endpoint) > MAX_SNAP_M:
                raise Unavailable("excessive_snap")
            if waypoints is None:
                continue  # ORS exposes snapped positions through the geometry itself.
            waypoint = waypoints[i]
            snapped = Point.from_geojson(waypoint["location"])
            offset = number(waypoint["distance"])
            if offset < 0 or snapped.separation(endpoint) > 5:
                raise Unavailable("invalid_response")
            if max(offset, original.separation(snapped)) > MAX_SNAP_M:
                raise Unavailable("excessive_snap")
        if meters + 2 < points[0].separation(points[-1]) or (meters > 0 and seconds == 0):
            raise Unavailable("invalid_response")
    except (KeyError, IndexError, TypeError, OverflowError):
        raise Unavailable("invalid_response") from None
    return {"geometry": {"type": "LineString", "coordinates": coords},
            "distance_m": meters, "duration_s": seconds,
            "calculated_at": datetime.now(timezone.utc).isoformat()}


class RoadRouter:
    provider = "osrm"
    profile = "driving"
    preference = "default"

    def __init__(self, url=None, *, transport=None, clock=time.monotonic, retention=3600):
        self.base = (url or "").strip().rstrip("/")
        self.transport = transport
        self.clock = clock
        self.retention = retention
        self.cache = OrderedDict()
        self.pending = {}
        self.failures = OrderedDict()
        self.stats = Counter()

    def cache_key(self, source, destination):
        # Ordered endpoints. Both adapters use full 2D geometry and metric units.
        return (self.provider, self.base, self.profile, self.preference, source, destination)

    def _expire(self, key):
        entry = self.cache.pop(key, None)
        if entry:
            entry[2].cancel()

    async def plan(self, source, destination, refresh=False):
        # Called on one ASGI worker event loop. Share only geometry and costs,
        # never access decisions or identity. Recheck ownership for every request.
        if not self.base:
            raise Unavailable("not_configured")
        key = self.cache_key(source, destination)
        now = self.clock()
        if refresh:
            self.stats["manual"] += 1
        while self.cache and now - next(iter(self.cache.values()))[0] >= self.retention:
            self._expire(next(iter(self.cache)))
        cached = self.cache.get(key)
        if cached and (not refresh or now - cached[0] < REFRESH_COOLDOWN):
            self.stats["hits"] += 1
            if refresh:
                self.stats["cooldown"] += 1
            return dict(cached[1], age_seconds=int(now - cached[0]))
        task = self.pending.get(key)
        if task is not None:
            self.stats["deduplicated"] += 1
        else:
            # Also throttle unsuccessful recalculations. Never replace a valid
            # plan with an error, or let a retry extend the retention window.
            while self.failures and now >= next(iter(self.failures.values()))[0]:
                self.failures.popitem(last=False)
            failed = self.failures.get(key)
            if failed and now < failed[0]:
                self.stats["cooldown"] += 1
                raise Unavailable(failed[1])
            if len(self.pending) >= 8:
                raise Unavailable("busy")
            self.stats["misses"] += 1
            task = asyncio.create_task(self._load(key))
            self.pending[key] = task
        # A disconnected client must not cancel another reader's shared request.
        result, reason = await asyncio.shield(task)
        if reason:
            raise Unavailable(reason)
        return dict(result, age_seconds=0)

    async def _load(self, key):
        try:
            result = await asyncio.wait_for(self._request(*key[-2:]), timeout=7)
            result["provider"] = self.provider
            result["profile"] = self.profile
            self.failures.pop(key, None)
            self._expire(key)
            timer = asyncio.get_running_loop().call_later(self.retention, self._expire, key)
            self.cache[key] = (self.clock(), result, timer)
            while len(self.cache) > 32:
                self._expire(next(iter(self.cache)))
            return result, None
        except (asyncio.TimeoutError, httpx.TimeoutException):
            reason = "timeout"
        except Unavailable as exc:
            reason = str(exc)
        except (ValueError, RecursionError, OverflowError, httpx.DecodingError):
            reason = "invalid_response"
        except (httpx.HTTPError, httpx.InvalidURL):
            reason = "provider_error"
        finally:
            self.pending.pop(key, None)
        self.failures.pop(key, None)
        cooldown = REFRESH_COOLDOWN if key in self.cache else 5
        self.failures[key] = (self.clock() + cooldown, reason)
        while len(self.failures) > 32:
            self.failures.popitem(last=False)
        return None, reason

    async def _request(self, source, destination):
        try:
            parsed = urlsplit(self.base)
            if (parsed.scheme not in ("https", "http") or not parsed.hostname or
                    parsed.username is not None or parsed.query or parsed.fragment or
                    "\\" in self.base or any(c.isspace() for c in self.base)):
                raise ValueError()
            url = httpx.URL(f"{self.base}/route/v1/{self.profile}/{source.osrm()};{destination.osrm()}")
        except (ValueError, httpx.InvalidURL):
            raise Unavailable("invalid_configuration") from None
        params = {"overview": "full", "geometries": "geojson", "alternatives": "false",
                  "steps": "false", "radiuses": f"{MAX_SNAP_M};{MAX_SNAP_M}"}
        async with httpx.AsyncClient(transport=self.transport, trust_env=False, follow_redirects=False,
                                     timeout=httpx.Timeout(5, connect=2)) as client:
            async with client.stream("GET", url, params=params, headers={"Accept-Encoding": "identity"}) as res:
                if res.status_code not in (200, 400):
                    raise Unavailable("provider_error")
                payload = await read_json(res)
                if res.status_code != 200 and not (isinstance(payload, dict) and
                                                   payload.get("code") in ("NoRoute", "NoSegment")):
                    raise Unavailable("provider_error")
                return parse_plan(payload, source, destination)


async def read_json(response):
    raw = bytearray()
    async for chunk in response.aiter_bytes():
        if len(raw) + len(chunk) > MAX_BYTES:
            raise Unavailable("invalid_response")
        raw.extend(chunk)
    return json.loads(raw)
