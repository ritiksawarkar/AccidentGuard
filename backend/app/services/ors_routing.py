"""OpenRouteService adapter. One instance per ASGI worker, shared by both roles."""
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import time

import httpx
from pydantic import SecretStr

from app.services.road_routing import RoadRouter, Unavailable, read_json, validated_plan
from app.services.navigation_guidance import valid_steps


def retry_delay(header):
    """Accept delta seconds or an HTTP date without trusting response text for logging."""
    if not header:
        return 0
    try:
        value = header.strip()
        if value.isascii() and value.isdecimal():
            return float(int(value))
        timestamp = parsedate_to_datetime(value)
        return max(0, (timestamp - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError, IndexError):
        return 0


class RequestBudget:
    """Rolling limits for outbound attempts. Cache hits and coalesced readers are free."""
    def __init__(self, minute_limit, daily_limit, clock):
        self.clock = clock
        self.minute_limit = minute_limit
        self.daily_limit = daily_limit
        self.minute = deque()
        self.day = deque()
        self.resume_at = 0
        self.reason = "rate_limited"
        self.failures = 0

    def reserve(self):
        # No await between checking and recording. All requests share one event loop.
        now = self.clock()
        if now < self.resume_at:
            raise Unavailable(self.reason)
        for window, span in ((self.minute, 60), (self.day, 86400)):
            while window and now - window[0] >= span:
                window.popleft()
        if len(self.day) >= self.daily_limit:
            raise Unavailable("daily_limit")
        if len(self.minute) >= self.minute_limit:
            raise Unavailable("rate_limited")
        self.minute.append(now)
        self.day.append(now)

    def pause(self, reason, delay=0):
        self.failures = min(6, self.failures + 1)
        minimum = {"provider_auth": 300, "rate_limited": 60}.get(reason, 2 ** self.failures)
        until = self.clock() + max(minimum, delay)
        if until > self.resume_at:
            self.resume_at = until
            self.reason = reason


def parse_ors(payload, source, destination):
    try:
        if payload["type"] != "FeatureCollection" or not isinstance(payload["features"], list):
            raise Unavailable("invalid_response")
        feature = payload["features"][0]
        if feature["type"] != "Feature":
            raise Unavailable("invalid_response")
        summary = feature["properties"]["summary"]
        plan = validated_plan(feature["geometry"], summary["distance"], summary["duration"],
                              source, destination)
        plan["navigation_steps"] = valid_steps(feature["properties"].get("segments"),
                                               len(plan["geometry"]["coordinates"]))
        return plan
    except (KeyError, IndexError, TypeError, OverflowError):
        raise Unavailable("invalid_response") from None


class OrsRouter(RoadRouter):
    provider = "ors"
    profile = "driving-car"
    preference = "fastest"

    def __init__(self, url, key: SecretStr | None, per_minute=40, per_day=2000,
                 *, transport=None, clock=time.monotonic, retention=3600):
        super().__init__(url, transport=transport, clock=clock, retention=retention)
        self._key = key
        self.budget = RequestBudget(per_minute, per_day, clock)

    async def _load(self, key):
        result, reason = await super()._load(key)
        if reason in ("timeout", "provider_error", "invalid_response") and self.clock() >= self.budget.resume_at:
            self.budget.pause(reason)
        elif result is not None and self.clock() >= self.budget.resume_at:
            self.budget.failures = 0
        return result, reason

    async def _request(self, source, destination):
        # Pin the destination before materializing the secret. No redirects or proxy env.
        if self.base != "https://api.heigit.org/openrouteservice/v2/directions/driving-car/geojson":
            raise Unavailable("invalid_configuration")
        if not self._key:
            raise Unavailable("not_configured")
        value = self._key.get_secret_value()
        if not value.strip():
            raise Unavailable("not_configured")
        if not value.isascii() or not value.isprintable() or value != value.strip():
            raise Unavailable("invalid_configuration")
        self.budget.reserve()
        body = {
            "coordinates": [[p.longitude, p.latitude] for p in (source, destination)],
            "preference": self.preference, "units": "m", "geometry": True,
            "instructions": True, "elevation": False, "geometry_simplify": False,
        }
        headers = {"Authorization": value, "Content-Type": "application/json",
                   "Accept": "application/geo+json", "Accept-Encoding": "identity"}
        async with httpx.AsyncClient(transport=self.transport, trust_env=False, follow_redirects=False,
                                     timeout=httpx.Timeout(5, connect=2)) as client:
            async with client.stream("POST", self.base, json=body, headers=headers) as response:
                status = response.status_code
                if status != 200:
                    wait = retry_delay(response.headers.get("retry-after"))
                    if status in (400, 404):
                        payload = await read_json(response)
                        error = payload.get("error") if isinstance(payload, dict) else None
                        if isinstance(error, dict) and error.get("code") in (2009, 2010, 2016):
                            if wait:
                                self.budget.pause("rate_limited", wait)
                            raise Unavailable("no_route")
                    reason = {401: "provider_auth", 403: "provider_auth",
                              429: "rate_limited"}.get(status, "provider_error")
                    self.budget.pause(reason, wait)
                    raise Unavailable(reason)
                return parse_ors(await read_json(response), source, destination)
