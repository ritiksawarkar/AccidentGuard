import sys

from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timezone, timedelta

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1]),
)

from app.services.ambulance_arrival import (
    verify_arrival,
    distance_between,
)

now = datetime.now(
    timezone.utc
).replace(tzinfo=None, microsecond=0)

started = now - timedelta(minutes=10)

dispatch = SimpleNamespace(
    id=1,
    ambulance_id=10,
    driver_user_id=20,
    hospital_id=30,
    receiving_hospital_id=31,
    status="EN_ROUTE_TO_VICTIM",
    victim_latitude=21.1458,
    victim_longitude=79.0882,
    assigned_at=started,
)

latest = SimpleNamespace(
    dispatch_id=1,
    ambulance_id=10,
    driver_user_id=20,
    latitude=21.1458,
    longitude=79.0882,
    accuracy_m=8.0,
    is_mock=False,
    captured_at=now,
    received_at=now,
    assignment_started_at=started,
)

assignment = SimpleNamespace(
    ambulance_id=10,
    driver_user_id=20,
    hospital_id=30,
    assigned_at=started,
)

membership = SimpleNamespace(
    user_id=20,
    hospital_id=30,
    status="ACCEPTED",
    duty_status="ON_DUTY",
    updated_at=started,
)

hospital = SimpleNamespace(
    id=31,
    latitude=21.1600,
    longitude=79.1000,
    is_active=True,
)

passed = 0


def check(label, condition):

    global passed

    assert condition, label

    passed += 1

    print("PASS:", label)


def changed(obj, **values):

    return SimpleNamespace(
        **{**vars(obj), **values}
    )


def verify(
    gps=latest,
    rescue=dispatch,
    assigned=assignment,
    member=membership,
    action="ARRIVE_AT_VICTIM",
    receiving=hospital,
):

    return verify_arrival(
        rescue,
        gps,
        assigned,
        member,
        action,
        receiving_hospital=receiving,
        now=now,
    )


def reject(label, reason, **kwargs):

    result = verify(**kwargs)

    check(
        label,
        not result.verified
        and result.reason == reason,
    )


check(
    "Identical coordinates have zero distance",
    distance_between(21.1458, 79.0882, 21.1458, 79.0882) == 0,
)

check(
    "Haversine distance calculation correct",
    111000 < distance_between(0, 0, 1, 0) < 112000,
)

result = verify()

check(
    "Fresh GPS at victim location verified",
    result.verified,
)

check(
    "Victim arrival radius is 100 metres",
    result.allowed_radius_m == 100,
)

check(
    "Actual distance returned",
    result.distance_m == 0,
)

check(
    "GPS accuracy returned",
    result.accuracy_m == 8,
)

check(
    "Nearby ambulance arrival accepted",
    verify(
        gps=changed(latest, latitude=21.1462)
    ).verified,
)

reject(
    "Distant ambulance arrival rejected",
    "OUTSIDE_ARRIVAL_RADIUS",
    gps=changed(latest, latitude=21.1558),
)

reject(
    "GPS uncertainty included",
    "OUTSIDE_ARRIVAL_RADIUS",
    gps=changed(
        latest,
        latitude=21.1466,
        accuracy_m=20,
    ),
)

reject(
    "Missing GPS rejected",
    "GPS_UNAVAILABLE",
    gps=None,
)

reject(
    "Mock GPS rejected",
    "MOCK_LOCATION",
    gps=changed(latest, is_mock=True),
)

for field in (
    "ambulance_id",
    "driver_user_id",
    "dispatch_id",
):

    reject(
        "Incorrect " + field + " rejected",
        "GPS_IDENTITY_MISMATCH",
        gps=changed(latest, **{field: 999}),
    )

reject(
    "Idle ambulance GPS rejected",
    "GPS_IDENTITY_MISMATCH",
    gps=changed(latest, dispatch_id=None),
)

for field in (
    "captured_at",
    "received_at",
):

    reject(
        "Stale " + field + " rejected",
        "GPS_STALE",
        gps=changed(
            latest,
            **{
                field: now - timedelta(seconds=16)
            },
        ),
    )

check(
    "Fifteen-second GPS accepted",
    verify(
        gps=changed(
            latest,
            captured_at=now-timedelta(seconds=15),
        )
    ).verified,
)

reject(
    "Future capture timestamp rejected",
    "GPS_FUTURE_TIMESTAMP",
    gps=changed(
        latest,
        captured_at=now+timedelta(seconds=6),
    ),
)

reject(
    "Future receive timestamp rejected",
    "GPS_FUTURE_TIMESTAMP",
    gps=changed(
        latest,
        received_at=now+timedelta(seconds=1),
    ),
)

for accuracy in (
    0, -1, 31, float("nan"), float("inf"), None
):

    reject(
        "Invalid GPS accuracy rejected: " + str(accuracy),
        "GPS_ACCURACY_INSUFFICIENT",
        gps=changed(latest, accuracy_m=accuracy),
    )

reject(
    "Invalid latitude rejected",
    "GPS_COORDINATES_INVALID",
    gps=changed(latest, latitude=91),
)

reject(
    "Invalid longitude rejected",
    "GPS_COORDINATES_INVALID",
    gps=changed(latest, longitude=181),
)

reject(
    "Missing victim destination rejected",
    "DESTINATION_UNAVAILABLE",
    rescue=changed(dispatch, victim_latitude=None),
)

reject(
    "Off-duty driver rejected",
    "DRIVER_NOT_AUTHORIZED",
    member=changed(membership, duty_status="OFF_DUTY"),
)

reject(
    "Revoked membership rejected",
    "DRIVER_NOT_AUTHORIZED",
    member=changed(membership, status="REVOKED"),
)

reject(
    "Missing assignment rejected",
    "DRIVER_NOT_AUTHORIZED",
    assigned=None,
)

reject(
    "Incorrect assignment rejected",
    "DRIVER_NOT_AUTHORIZED",
    assigned=changed(assignment, driver_user_id=999),
)

reject(
    "Previous assignment GPS rejected",
    "GPS_ASSIGNMENT_CHANGED",
    gps=changed(
        latest,
        assignment_started_at=started-timedelta(hours=1),
    ),
)

reject(
    "Previous duty generation rejected",
    "GPS_GENERATION_CHANGED",
    member=changed(
        membership,
        updated_at=now+timedelta(seconds=1),
    ),
)

reject(
    "GPS predating dispatch rejected",
    "GPS_GENERATION_CHANGED",
    rescue=changed(
        dispatch,
        assigned_at=now+timedelta(seconds=1),
    ),
)

reject(
    "Invalid rescue phase rejected",
    "INVALID_ARRIVAL_PHASE",
    rescue=changed(dispatch, status="ASSIGNED"),
)

reject(
    "Invalid arrival action rejected",
    "INVALID_ARRIVAL_ACTION",
    action="COMPLETE_RESCUE",
)

transport = changed(
    dispatch,
    status="EN_ROUTE_TO_HOSPITAL",
)

hospital_gps = changed(
    latest,
    latitude=hospital.latitude,
    longitude=hospital.longitude,
)

result = verify(
    gps=hospital_gps,
    rescue=transport,
    action="ARRIVE_AT_HOSPITAL",
)

check(
    "Receiving hospital arrival verified",
    result.verified,
)

check(
    "Hospital arrival radius is 150 metres",
    result.allowed_radius_m == 150,
)

reject(
    "Wrong receiving hospital rejected",
    "DESTINATION_UNAVAILABLE",
    rescue=transport,
    gps=hospital_gps,
    receiving=changed(hospital, id=999),
    action="ARRIVE_AT_HOSPITAL",
)

reject(
    "Inactive receiving hospital rejected",
    "DESTINATION_UNAVAILABLE",
    rescue=transport,
    gps=hospital_gps,
    receiving=changed(hospital, is_active=False),
    action="ARRIVE_AT_HOSPITAL",
)

reject(
    "Distant hospital arrival rejected",
    "OUTSIDE_ARRIVAL_RADIUS",
    rescue=transport,
    gps=latest,
    action="ARRIVE_AT_HOSPITAL",
)

reject(
    "Hospital arrival before transport blocked",
    "INVALID_ARRIVAL_PHASE",
    action="ARRIVE_AT_HOSPITAL",
)

print("\n=== FINAL RESULT ===")
print("Total checks:", passed)
print("Failed checks: 0")
print("GPS ARRIVAL VERIFICATION: PASS")
print("Database writes: 0")
print("External API requests: 0")
