"""Standalone only. No application startup, configured settings, database or network."""
if __name__ != "__main__":
    raise RuntimeError("Run in a dedicated interpreter")

import asyncio
import math
import json
import secrets
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime
from pydantic import SecretStr
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace

import httpx
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, declarative_base
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
database = ModuleType("app.database")
database.Base = declarative_base()
database.get_db = lambda: None
sys.modules["app.database"] = database
config = ModuleType("app.config")
config.settings = SimpleNamespace(ROUTING_PROVIDER="osrm", ROUTING_PROVIDER_URL=None)
sys.modules["app.config"] = config

from app.models import Accident, Hospital, HospitalEmergencyAlert, Vehicle, User
from app.routers import routing
from app.services.ors_routing import OrsRouter, parse_ors, retry_delay
from app.services.road_routing import Point, RoadRouter, Unavailable, parse_plan

A, B = Point(0, 0), Point(0.01, 0.02)
BASE = "https://routing.invalid/base"


def sample():
    return {"code": "Ok", "waypoints": [
        {"location": [0.0001, 0], "distance": 11}, {"location": [0.02, 0.01], "distance": 0}],
        "routes": [{"geometry": {"type": "LineString",
                    "coordinates": [[0.0001, 0], [0.012, 0.013], [0.02, 0.01]]},
                    "distance": 3150.5, "duration": 125.25}]}


class Provider(unittest.IsolatedAsyncioTestCase):
    def test_coordinates(self):
        self.assertEqual(A.osrm(), "0.0000000,0.0000000")
        Point(-90, 180)
        for args in [(91, 0), (0, -181), (math.nan, 1), (True, 0), (None, 0), (0, math.inf)]:
            with self.assertRaises(Unavailable):
                Point(*args)

    async def test_order_geometry_units_and_privacy(self):
        def upstream(request):
            self.assertEqual(request.url.path, "/base/route/v1/driving/0.0000000,0.0000000;0.0200000,0.0100000")
            self.assertEqual(request.url.params["geometries"], "geojson")
            self.assertEqual(request.url.params["overview"], "full")
            self.assertFalse({"authorization", "cookie", "proxy-authorization"} & set(request.headers))
            return httpx.Response(200, json=sample())
        result = await RoadRouter(BASE, transport=httpx.MockTransport(upstream)).plan(A, B)
        self.assertEqual(result["geometry"]["coordinates"][1], [0.012, 0.013])
        self.assertEqual((result["distance_m"], result["duration_s"]), (3150.5, 125.25))
        self.assertTrue(result["calculated_at"])

    async def test_disabled_or_invalid_configuration(self):
        for url, reason in [(None, "not_configured"), ("ftp://routing.invalid", "invalid_configuration"),
                            (BASE + "?x=y", "invalid_configuration")]:
            with self.assertRaisesRegex(Unavailable, reason):
                await RoadRouter(url, transport=httpx.MockTransport(lambda _: self.fail())).plan(A, B)

    async def test_failures(self):
        async def timeout(request):
            raise httpx.ReadTimeout("test")
        for response, reason in [(httpx.Response(400, json={"code": "NoRoute"}), "no_route"),
                (httpx.Response(200, json={"code": "NoSegment"}), "no_route"),
                (httpx.Response(200, content=b"{"), "invalid_response"),
                (httpx.Response(302, headers={"location": BASE}), "provider_error"),
                (httpx.Response(503), "provider_error"), (None, "timeout")]:
            transport = httpx.MockTransport(timeout if response is None else lambda _: response)
            service = RoadRouter(BASE, transport=transport)
            with self.assertRaisesRegex(Unavailable, reason):
                await service.plan(A, B)
            self.assertFalse(service.pending or service.cache)

    def test_malformed_or_excessive_snap(self):
        for invalid in [None, {}, {"code": "Ok", "routes": []}]:
            with self.assertRaises(Unavailable):
                parse_plan(invalid, A, B)
        for patch in [{"duration": -1}, {"distance": True}, {"distance": float("nan")},
                      {"geometry": {"type": "LineString", "coordinates": [[0, 0], [0, 91]]}}]:
            data = sample()
            data["routes"][0].update(patch)
            with self.assertRaises(Unavailable):
                parse_plan(data, A, B)
        data = sample()
        data["waypoints"][0]["distance"] = 101
        with self.assertRaisesRegex(Unavailable, "excessive_snap"):
            parse_plan(data, A, B)
        with self.assertRaisesRegex(Unavailable, "excessive_snap"):
            parse_plan(sample(), Point(1, 1), B)

    async def test_cache_and_concurrency_limits(self):
        async def upstream(request):
            await asyncio.sleep(0)
            return httpx.Response(200, json=sample())
        service = RoadRouter(BASE, transport=httpx.MockTransport(upstream))
        results = await asyncio.gather(*(service.plan(Point(0, i / 1e6), B) for i in range(9)),
                                       return_exceptions=True)
        self.assertEqual([str(r) for r in results if isinstance(r, Exception)], ["busy"])
        for i in range(8, 33):
            await service.plan(Point(0, i / 1e6), B)
        self.assertEqual(len(service.cache), 32)
        self.assertNotIn(service.cache_key(A, B), service.cache)

    async def test_dedup_expiry_refresh_and_cancellation(self):
        calls = []
        now = 0
        async def upstream(request):
            calls.append(request.url.path)
            await asyncio.sleep(0.01)
            return httpx.Response(200, json=sample())
        service = RoadRouter(BASE, clock=lambda: now, transport=httpx.MockTransport(upstream))
        readers = [asyncio.create_task(service.plan(A, B)) for _ in range(4)]
        await asyncio.sleep(0)
        readers[0].cancel()
        await asyncio.gather(*readers, return_exceptions=True)
        self.assertEqual(len(calls), 1)
        now = 59
        self.assertEqual((await service.plan(A, B))["age_seconds"], 59)
        now = 60
        self.assertEqual((await service.plan(A, B))["age_seconds"], 60)
        now = 300
        self.assertEqual((await service.plan(A, B))["age_seconds"], 300)
        self.assertEqual(len(calls), 1)
        self.assertEqual(service.stats["deduplicated"], 3)
        await service.plan(A, B, refresh=True)
        for _ in range(10):
            await service.plan(A, B, refresh=True)
        self.assertEqual(len(calls), 2)
        self.assertEqual(service.stats["cooldown"], 10)
        now = 3900
        self.assertEqual((await service.plan(A, B))["age_seconds"], 0)
        self.assertEqual(len(calls), 3)


ORS_URL = "https://api.heigit.org/openrouteservice/v2/directions/driving-car/geojson"


def geojson():
    route = sample()["routes"][0]
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": route["geometry"],
         "properties": {"summary": {"distance": route["distance"], "duration": route["duration"]}}}]}


class OpenRouteService(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.key = SecretStr(secrets.token_urlsafe(24))
        self.now = 0
        self.count = 0

    def service(self, handler, **limits):
        def mock(request):
            self.count += 1
            return handler(request)
        return OrsRouter(ORS_URL, self.key, transport=httpx.MockTransport(mock),
                         clock=lambda: self.now, **limits)

    async def test_contract_and_provider_selection(self):
        def upstream(request):
            self.assertEqual(request.method, "POST")
            self.assertTrue(str(request.url) == ORS_URL)
            self.assertTrue(request.headers.get("Authorization") == self.key.get_secret_value())
            self.assertEqual(request.headers["Accept"], "application/geo+json")
            self.assertEqual(request.headers["Content-Type"], "application/json")
            self.assertEqual(json.loads(request.content), {
                "coordinates": [[0, 0], [0.02, 0.01]], "preference": "fastest", "units": "m",
                "geometry": True, "instructions": False, "elevation": False, "geometry_simplify": False})
            return httpx.Response(200, json=geojson())

        settings = SimpleNamespace(ROUTING_PROVIDER="ors", ORS_API_URL=ORS_URL,
                                   ORS_API_KEY=self.key, ORS_RATE_LIMIT_PER_MINUTE=40,
                                   ORS_DAILY_REQUEST_LIMIT=2000)
        service = routing.configured_router(settings)
        self.assertIsInstance(service, OrsRouter)
        service.transport = httpx.MockTransport(upstream)
        result = await service.plan(A, B)
        self.assertEqual(result["provider"], "ors")
        self.assertEqual(result["geometry"]["coordinates"][1], [0.012, 0.013])
        self.assertEqual((result["distance_m"], result["duration_s"]), (3150.5, 125.25))
        self.assertFalse(self.key.get_secret_value() in str(result))

    async def test_no_credentials_or_unapproved_destination(self):
        for url, key in [(None, self.key), (ORS_URL, None), (ORS_URL, SecretStr("")),
                         (BASE, self.key), (ORS_URL + "?other=1", self.key)]:
            with self.assertRaises(Unavailable):
                await OrsRouter(url, key, transport=httpx.MockTransport(lambda _: self.fail())).plan(A, B)

    def test_geometry_summary_and_snap_validation(self):
        for payload in [{}, {"type": "FeatureCollection", "features": []}, None]:
            with self.assertRaisesRegex(Unavailable, "invalid_response"):
                parse_ors(payload, A, B)
        for patch in [{"geometry": None}, {"geometry": {"type": "LineString", "coordinates": []}},
                      {"properties": {}}, {"properties": {"summary": {"duration": -1, "distance": 0}}}]:
            payload = geojson()
            payload["features"][0].update(patch)
            with self.assertRaisesRegex(Unavailable, "invalid_response"):
                parse_ors(payload, A, B)
        with self.assertRaisesRegex(Unavailable, "excessive_snap"):
            parse_ors(geojson(), Point(1, 1), B)

    async def test_shared_limits_dedup_cache_and_windows(self):
        service = self.service(lambda _: httpx.Response(200, json=geojson()), per_minute=1, per_day=2)
        await asyncio.gather(*(service.plan(A, B) for _ in range(4)))
        await service.plan(A, B)
        self.assertEqual(self.count, 1)
        self.now = 10
        with self.assertRaisesRegex(Unavailable, "rate_limited"):
            await service.plan(Point(0, 0.0001), B)
        self.now = 60
        await service.plan(A, B, refresh=True)
        self.now = 120
        with self.assertRaisesRegex(Unavailable, "daily_limit"):
            await service.plan(A, B, refresh=True)
        self.assertEqual((await service.plan(A, B))["age_seconds"], 60)
        self.assertEqual(self.count, 2)
        self.now = 86400
        await service.plan(A, B)
        self.assertEqual(self.count, 3)

    async def test_retained_plan_failure_and_manual_cooldown(self):
        def handler(request):
            if self.now == 300:
                raise httpx.ReadTimeout("offline")
            return httpx.Response(200, json=geojson())
        service = self.service(handler)
        initial = await service.plan(A, B)
        self.now = 300
        with self.assertRaisesRegex(Unavailable, "timeout"):
            await service.plan(A, B, refresh=True)
        self.now = 329
        with self.assertRaisesRegex(Unavailable, "timeout"):
            await service.plan(A, B, refresh=True)
        self.assertEqual(await service.plan(A, B), dict(initial, age_seconds=329))
        self.assertEqual(self.count, 2)
        self.now = 330
        await service.plan(A, B, refresh=True)
        self.assertEqual(self.count, 3)

    async def test_defining_parameters_and_retention(self):
        service = self.service(lambda _: httpx.Response(200, json=geojson()))
        service.retention = 600
        await service.plan(A, B)
        self.assertNotEqual(service.cache_key(A, B), service.cache_key(B, A))
        self.assertNotEqual(service.cache_key(A, B), RoadRouter(BASE).cache_key(A, B))
        await service.plan(Point(0, 0.0003), B)
        await service.plan(A, Point(0.0103, 0.02))
        self.assertEqual(self.count, 3)
        self.now = 599
        self.assertEqual((await service.plan(A, B))["age_seconds"], 599)
        self.now = 600
        await service.plan(A, B)
        self.assertEqual(self.count, 4)

    async def test_http_errors_and_shared_cooldowns(self):
        for status, reason in [(401, "provider_auth"), (403, "provider_auth"), (429, "rate_limited"),
                               (503, "provider_error"), (500, "provider_error"), (307, "provider_error")]:
            service = self.service(lambda _: httpx.Response(status, headers={
                "Retry-After": "600", "Location": BASE}))
            before = self.count
            with self.assertRaisesRegex(Unavailable, reason):
                await service.plan(A, B)
            self.now += 599
            with self.assertRaisesRegex(Unavailable, reason):
                await service.plan(Point(0, 0.0001), B)
            self.assertEqual(self.count - before, 1)
            self.assertEqual(len(service.budget.day), 1)
            self.now += 1
            with self.assertRaisesRegex(Unavailable, reason):
                await service.plan(A, B)
            self.assertEqual(self.count - before, 2)
        later = datetime.now(timezone.utc) + timedelta(minutes=10)
        self.assertTrue(590 < retry_delay(format_datetime(later, usegmt=True)) <= 600)
        self.assertEqual(retry_delay("invalid"), 0)

    async def test_timeout_unroutable_and_invalid_body(self):
        def timeout(_):
            raise httpx.ReadTimeout("offline")
        for handler, reason in [(timeout, "timeout"),
                (lambda _: httpx.Response(404, json={"error": {"code": 2009}}), "no_route"),
                (lambda _: httpx.Response(200, content=b"invalid"), "invalid_response")]:
            service = self.service(handler)
            with self.assertRaisesRegex(Unavailable, reason):
                await service.plan(A, B)
            self.assertFalse(service.cache)
            self.assertEqual(len(service.budget.day), 1)


class Access(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        database.Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.db.add_all([User(id=i, full_name=str(i), email=str(i), phone_number=str(i),
                              password_hash="unused") for i in (1, 2)])
        self.db.add_all([Hospital(id=i, name=str(i), email=str(i), address="unit", phone_number=str(i),
                                  password_hash="unused", latitude=0, longitude=0) for i in (1, 2)])
        self.db.add(Vehicle(id=1, user_id=1, name="unit", vehicle_number="unit"))
        self.db.add(Accident(id=1, vehicle_id=1, date_str="test", time_str="test",
                             latitude=B.latitude, longitude=B.longitude, status="ambulance_dispatched"))
        self.db.add(HospitalEmergencyAlert(id=1, hospital_id=1, accident_id=1,
                                          status="DISPATCHED", damage_severity="unknown"))
        self.db.commit()
        self.app = FastAPI()
        self.app.include_router(routing.router)
        self.app.dependency_overrides[database.get_db] = lambda: self.db
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test.invalid")
        self.addAsyncCleanup(self.client.aclose)
        self.calls = []
        def upstream(request):
            self.calls.append(request)
            return httpx.Response(200, json=sample())
        routing.roads = RoadRouter(BASE, transport=httpx.MockTransport(upstream))
        self.owner = "/api/accidents/1/route"
        self.responder = "/api/hospitals/accidents/1/route"

    def identity(self, i):
        self.app.dependency_overrides[routing.get_current_user] = lambda: self.db.get(User, i)
        self.app.dependency_overrides[routing.get_current_hospital] = lambda: self.db.get(Hospital, i)

    async def test_auth_ownership_and_cache_isolation(self):
        for path in (self.owner, self.responder):
            self.assertEqual((await self.client.get(path)).status_code, 401)
        self.identity(1)
        for path in (self.owner, self.responder):
            response = await self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response.headers["cache-control"])
            result = response.json()["data"]
            self.assertEqual(result["source"]["longitude"], 0)
            self.assertEqual(result["destination"]["longitude"], B.longitude)
            self.assertEqual(result["status"], "available")
        self.identity(2)
        for path in (self.owner, self.responder):
            self.assertEqual((await self.client.get(path)).status_code, 404)
        self.assertEqual(len(self.calls), 1)

    async def test_ors_end_to_end_mocked_contract(self):
        self.identity(1)
        now = 0
        routing.roads = OrsRouter(ORS_URL, SecretStr(secrets.token_urlsafe(20)), per_minute=1,
                                  clock=lambda: now,
                                  transport=httpx.MockTransport(lambda _: httpx.Response(200, json=geojson())))
        for path in (self.responder, self.owner):
            result = (await self.client.get(path)).json()["data"]
            self.assertEqual((result["status"], result["provider"]), ("available", "ors"))
            self.assertEqual(result["source"]["longitude"], 0)
            self.assertEqual(result["geometry"]["coordinates"][0][0], 0.0001)
            self.assertEqual(result["profile"], "driving-car")
            self.assertEqual(result["age_seconds"], now)
            now = 301
        self.assertEqual(routing.roads.stats["hits"], 1)
        self.identity(2)
        self.assertEqual((await self.client.get(self.owner)).status_code, 404)
        self.assertEqual((await self.client.get(self.responder)).status_code, 404)
        self.assertEqual(len(routing.roads.budget.day), 1)

    async def test_missing_gps_and_provider_off(self):
        self.identity(1)
        routing.roads = RoadRouter()
        self.assertEqual((await self.client.get(self.owner)).json()["data"]["reason"], "not_configured")
        self.db.get(Accident, 1).latitude = None
        self.db.commit()
        for path in (self.owner, self.responder):
            data = (await self.client.get(path)).json()["data"]
            self.assertEqual(data["reason"], "missing_coordinates")
            self.assertEqual(data["source"], {"latitude": 0, "longitude": 0})
            self.assertIsNone(data["destination"])
            self.assertIsNone(data["geometry"])
            self.assertIsNone(data["distance_m"])
        self.assertFalse(self.calls)

    async def test_pending_and_closed_incidents(self):
        self.identity(1)
        incident, alert = self.db.get(Accident, 1), self.db.get(HospitalEmergencyAlert, 1)
        incident.status, alert.status = "pending", "PENDING"
        self.db.commit()
        self.assertEqual((await self.client.get(self.owner)).json()["data"]["reason"], "no_assignment")
        self.assertEqual((await self.client.get(self.responder)).json()["data"]["status"], "available")
        incident.status, alert.status = "cancelled", "CANCELLED"
        self.db.commit()
        self.assertEqual((await self.client.get(self.responder)).status_code, 404)
        self.assertEqual(len(self.calls), 1)


unittest.main(verbosity=2)
