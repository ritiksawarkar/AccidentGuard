import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as NS, ModuleType
from unittest.mock import patch
import sys
from app.services.ambulance_reroute import evaluate_sample, RerouteState
from app.services.ambulance_route_retirement import retire_completed_routes

NOW = datetime(2026, 12, 31, 1, 0)

class RerouteTests(unittest.TestCase):
    def setUp(self):
        self.route = NS(id=1, status="ACTIVE", dispatch_id=1, leg="TO_HOSPITAL",
            expires_at=NOW+timedelta(hours=1), geometry=[[79,21],[79.001,21]],
            distance_m=104, duration_seconds=20, destination_latitude=21.0008,
            destination_longitude=79.001)
    def sample(self, seq=1, speed=0.0, lat=21.0008, accuracy=10, mock=False):
        at=NOW+timedelta(seconds=seq*5)
        return NS(dispatch_id=1,tracking_session_id="session",sequence_number=seq,
            captured_at=at,received_at=at,accuracy_m=accuracy,is_mock=mock,
            latitude=lat,longitude=79.001,speed_mps=speed,bearing_deg=None),at
    def test_stationary_near_destination(self):
        state=RerouteState()
        for seq in range(1,5):
            fix,at=self.sample(seq)
            d=evaluate_sample(self.route,fix,state,at);state=d.state
            self.assertEqual(d.reason,"NEAR_DESTINATION_STATIONARY")
            self.assertFalse(d.should_reroute)
            self.assertEqual(state.consecutive_deviations,0)
    def test_moving_near_destination_not_suppressed(self):
        state=RerouteState()
        for seq in range(1,4):
            fix,at=self.sample(seq,speed=8)
            d=evaluate_sample(self.route,fix,state,at);state=d.state
        self.assertTrue(d.should_reroute)
    def test_stationary_far_not_suppressed(self):
        state=RerouteState()
        for seq in range(1,4):
            fix,at=self.sample(seq,lat=21.003)
            d=evaluate_sample(self.route,fix,state,at);state=d.state
        self.assertTrue(d.should_reroute)
    def test_missing_speed_not_suppressed(self):
        fix,at=self.sample(speed=None)
        self.assertEqual(evaluate_sample(self.route,fix,RerouteState(),at).reason,"DEVIATION_PENDING")
    def test_weak_and_mock_never_reroute(self):
        for kwargs,reason in [({"accuracy":31},"GPS_ACCURACY_LOW"),({"mock":True},"MOCK_LOCATION")]:
            fix,at=self.sample(**kwargs)
            d=evaluate_sample(self.route,fix,RerouteState(),at)
            self.assertEqual(d.reason,reason);self.assertFalse(d.should_reroute)
    def test_transfer_not_suppressed(self):
        self.route.leg="TO_TRANSFER"
        fix,at=self.sample()
        self.assertEqual(evaluate_sample(self.route,fix,RerouteState(),at).reason,"DEVIATION_PENDING")

class RetirementTests(unittest.TestCase):
    def test_completed_only(self):
        with self.assertRaises(ValueError): retire_completed_routes(None,NS(status="EN_ROUTE_TO_HOSPITAL"),NOW)
    def test_retire_active_routes_preserve_history_and_clear_lease(self):
        from unittest.mock import MagicMock
        models=ModuleType("app.models");models.AmbulanceRoute=type("Route",(),{});models.AmbulanceRouteState=type("State",(),{})
        db=MagicMock(); route=NS(status="ACTIVE",geometry=[[1,2],[3,4]],superseded_at=None)
        state=NS(lease_token="token",lease_expires_at=NOW,consecutive_deviations=3,last_result="ON_ROUTE")
        q=db.query.return_value.filter_by.return_value.with_for_update.return_value
        q.all.side_effect=[[state],[route]]
        with patch.dict(sys.modules,{"app.models":models}):
            self.assertEqual(retire_completed_routes(db,NS(id=7,status="COMPLETED"),NOW),1)
        self.assertEqual(route.status,"RETIRED");self.assertEqual(route.geometry,[[1,2],[3,4]])
        self.assertEqual(route.superseded_at,NOW);self.assertIsNone(state.lease_token)
        self.assertIsNone(state.lease_expires_at);self.assertEqual(state.last_result,"RESCUE_COMPLETED")
        self.assertFalse(db.commit.called);self.assertFalse(db.delete.called)

if __name__ == "__main__": unittest.main()
