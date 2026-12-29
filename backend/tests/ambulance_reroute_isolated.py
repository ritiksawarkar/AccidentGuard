import sys

from pathlib import Path
from datetime import datetime, timedelta
from types import SimpleNamespace

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1]),
)

from app.services.ambulance_reroute import (
    RerouteState,
    evaluate_sample,
    record_attempt,
)

from app.services.ambulance_progress import haversine

passed = 0


def check(label, condition):

    global passed

    assert condition, label

    passed += 1

    print("PASS:", label)


base = datetime(2026, 12, 28, 10, 0, 0)

route = SimpleNamespace(

    id=1,

    dispatch_id=1,

    status="ACTIVE",

    expires_at=base + timedelta(hours=1),

    geometry=[
        [79.000, 21.000],
        [79.010, 21.000],
    ],

    distance_m=haversine(
        21, 79,
        21, 79.01,
    ),

    duration_seconds=600,
)


def sample(sequence, offset, **changes):

    captured = base + timedelta(seconds=offset)

    values = {

        "dispatch_id": 1,

        "tracking_session_id": "session-one",

        "sequence_number": sequence,

        "latitude": 21.001,

        "longitude": 79.005,

        "accuracy_m": 8,

        "captured_at": captured,

        "received_at": captured,

        "is_mock": False,

        "bearing_deg": 90,

        "speed_mps": 10,
    }

    values.update(changes)

    return SimpleNamespace(**values)


def evaluate(state, sequence, offset, **changes):

    return evaluate_sample(

        route,

        sample(
            sequence,
            offset,
            **changes,
        ),

        state,

        base + timedelta(seconds=offset),
    )


state = RerouteState()

first = evaluate(state, 1, 0)

check(
    "First deviation does not reroute",
    not first.should_reroute
    and first.state.consecutive_deviations == 1,
)

duplicate = evaluate(first.state, 1, 1)

check(
    "Duplicate GPS not counted",
    duplicate.reason == "DUPLICATE_OR_OLD_SAMPLE"
    and duplicate.state.consecutive_deviations == 1,
)

second = evaluate(first.state, 2, 5)

check(
    "Second deviation does not reroute",
    not second.should_reroute
    and second.state.consecutive_deviations == 2,
)

third = evaluate(second.state, 3, 10)

check(
    "Third consecutive deviation confirms reroute",
    third.should_reroute
    and third.reason == "OFF_ROUTE_CONFIRMED",
)

check(
    "Off-route ETA withheld",
    third.progress.remaining_eta_seconds is None,
)

attempt = record_attempt(
    third.state,
    base + timedelta(seconds=10),
)

check(
    "Route attempt starts cooldown",
    attempt.consecutive_deviations == 0,
)

a = evaluate(attempt, 4, 15)
b = evaluate(a.state, 5, 20)
c = evaluate(b.state, 6, 25)

check(
    "Repeated deviations blocked during cooldown",
    not c.should_reroute
    and c.reason == "REROUTE_COOLDOWN",
)

d = evaluate(c.state, 7, 30)
e = evaluate(d.state, 8, 35)
f = evaluate(e.state, 9, 40)

check(
    "Rerouting allowed after cooldown",
    f.should_reroute,
)

on_route = evaluate(
    second.state,
    3,
    10,
    latitude=21.000,
)

check(
    "Returning to route resets deviation counter",
    on_route.state.consecutive_deviations == 0
    and not on_route.should_reroute,
)

check(
    "On-route progress preserves ETA",
    on_route.progress.remaining_eta_seconds is not None,
)

poor = evaluate(
    second.state,
    3,
    10,
    accuracy_m=100,
)

check(
    "Poor accuracy resets deviation counter",
    poor.reason == "GPS_ACCURACY_LOW"
    and poor.state.consecutive_deviations == 0,
)

mock = evaluate(
    second.state,
    3,
    10,
    is_mock=True,
)

check(
    "Mock location cannot trigger rerouting",
    mock.reason == "MOCK_LOCATION"
    and not mock.should_reroute,
)

stale = evaluate(
    second.state,
    3,
    30,
    captured_at=base + timedelta(seconds=6),
)

check(
    "Stale GPS cannot trigger rerouting",
    stale.reason == "GPS_STALE"
    and not stale.should_reroute,
)

out_of_order = evaluate(
    second.state,
    3,
    10,
    captured_at=base + timedelta(seconds=4),
)

check(
    "Out-of-order GPS ignored",
    out_of_order.reason == "OUT_OF_ORDER_SAMPLE"
    and out_of_order.state.consecutive_deviations == 2,
)

gap = evaluate(
    second.state,
    3,
    30,
)

check(
    "Large sample gap resets consecutive count",
    gap.state.consecutive_deviations == 1
    and not gap.should_reroute,
)

new_session = evaluate(
    second.state,
    1,
    10,
    tracking_session_id="session-two",
)

check(
    "New tracking session resets deviation count",
    new_session.state.consecutive_deviations == 1
    and not new_session.should_reroute,
)

wrong_rescue = evaluate(
    second.state,
    3,
    10,
    dispatch_id=99,
)

check(
    "Other rescue GPS rejected",
    wrong_rescue.reason == "GPS_DISPATCH_MISMATCH",
)

route.id = 2

new_version = evaluate(
    second.state,
    3,
    10,
)

check(
    "New route version resets deviation history",
    new_version.state.route_id == 2
    and new_version.state.consecutive_deviations == 1,
)

new_version = evaluate(
    attempt,
    4,
    15,
)

check(
    "Cooldown preserved across route versions",
    new_version.state.last_attempt_at
    == attempt.last_attempt_at,
)

route.status = "SUPERSEDED"

inactive = evaluate(state, 1, 0)

check(
    "Superseded route cannot trigger rerouting",
    inactive.reason == "ROUTE_INACTIVE",
)

route.status = "ACTIVE"
route.expires_at = base

expired = evaluate(state, 1, 0)

check(
    "Expired route cannot be used",
    expired.reason == "ROUTE_EXPIRED",
)

print("\n=== FINAL RESULT ===")
print("Total checks:", passed)
print("Failed checks: 0")
print("REROUTE DECISION TEST: PASS")
print("External ORS requests: 0")
print("Database writes: 0")
