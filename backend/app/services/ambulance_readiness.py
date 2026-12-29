import math

from app.models import (
    Hospital,
    Ambulance,
    User,
    HospitalDriverMembership as Membership,
    AmbulanceDriverAssignment as Assignment,
    AmbulanceLatestLocation as Latest,
)

from app.models.ambulance import utc_now
from app.services.ambulance_reservations import active_reservation

from app.services.ambulance_resource_guard import (
    transfer_resource_is_busy,
)

from app.routers.ambulance_drivers import hospital_approved

MAX_GPS_AGE = 15
MAX_GPS_ACCURACY = 30
MAX_FUTURE_SECONDS = 5


def evaluate_readiness(db, ambulance, driver):

    def blocked(reason):

        return {
            "ready": False,
            "reason": reason,
        }

    if ambulance is None or driver is None:
        return blocked("ASSIGNMENT_UNAVAILABLE")

    hospital = db.query(Hospital).filter_by(
        id=ambulance.hospital_id
    ).populate_existing().with_for_update().first()

    if (
        not hospital
        or not hospital.is_active
        or not hospital_approved(hospital.id)
    ):
        return blocked("HOSPITAL_NOT_VERIFIED")

    if (
        not ambulance.is_active
        or ambulance.fleet_status != "OPERATIONAL"
    ):
        return blocked("AMBULANCE_UNAVAILABLE")

    if not driver.is_active:
        return blocked("DRIVER_INACTIVE")

    member = db.query(Membership).filter_by(
        hospital_id=hospital.id,
        user_id=driver.id,
    ).populate_existing().with_for_update().first()

    if (
        not member
        or member.status != "ACCEPTED"
        or member.duty_status != "ON_DUTY"
    ):
        return blocked("DRIVER_NOT_READY")

    assignment = db.query(Assignment).filter_by(
        ambulance_id=ambulance.id,
        hospital_id=hospital.id,
        driver_user_id=driver.id,
    ).populate_existing().with_for_update().first()

    if not assignment:
        return blocked("ASSIGNMENT_CHANGED")

    if transfer_resource_is_busy(
        db,
        ambulance_id=ambulance.id,
        driver_user_id=driver.id,
    ):

        return blocked("TRANSFER_RESOURCE_BUSY")

    if active_reservation(
        db,
        ambulance_id=ambulance.id,
        driver_user_id=driver.id,
    ):
        return blocked("RESOURCE_BUSY")

    latest = db.query(Latest).filter_by(
        ambulance_id=ambulance.id
    ).populate_existing().with_for_update().first()

    return gps_readiness(ambulance, driver, assignment, member, latest)


def gps_readiness(ambulance, driver, assignment, member, latest):
    def blocked(reason):
        return {"ready": False, "reason": reason}

    if latest is None:
        return blocked("GPS_UNAVAILABLE")

    if latest.driver_user_id != driver.id:
        return blocked("GPS_DRIVER_MISMATCH")

    if latest.assignment_started_at != assignment.assigned_at:
        return blocked("GPS_ASSIGNMENT_MISMATCH")

    generation = max(
        assignment.assigned_at,
        member.updated_at,
    ).replace(microsecond=0)

    if (
        latest.captured_at < generation
        or latest.received_at < generation
    ):
        return blocked("GPS_BEFORE_CURRENT_DUTY")

    if latest.is_mock:
        return blocked("MOCK_LOCATION")

    if (
        not math.isfinite(latest.latitude)
        or not math.isfinite(latest.longitude)
        or not -90 <= latest.latitude <= 90
        or not -180 <= latest.longitude <= 180
    ):
        return blocked("INVALID_COORDINATES")

    now = utc_now()

    captured_age = (
        now - latest.captured_at
    ).total_seconds()

    received_age = (
        now - latest.received_at
    ).total_seconds()

    if (
        captured_age < -MAX_FUTURE_SECONDS
        or received_age < 0
    ):
        return blocked("INVALID_GPS_TIMESTAMP")

    age = max(
        0,
        captured_age,
        received_age,
    )

    if age > MAX_GPS_AGE:
        return blocked("GPS_STALE")

    if (
        not math.isfinite(latest.accuracy_m)
        or latest.accuracy_m <= 0
        or latest.accuracy_m > MAX_GPS_ACCURACY
    ):
        return blocked("GPS_ACCURACY_LOW")

    if not latest.tracking_session_id or latest.sequence_number <= 0:
        return blocked("GPS_SESSION_UNAVAILABLE")

    return {
        "ready": True,
        "reason": "GPS_QUALITY_READY",
        "ambulance_id": ambulance.id,
        "driver_user_id": driver.id,
        "latitude": latest.latitude,
        "longitude": latest.longitude,
        "accuracy_m": latest.accuracy_m,
        "age_seconds": round(age, 2),
    }


def ready_fleet(db, hospital, unit_id=None):
    """Bulk read for selection only. Dispatch still checks every condition under lock."""
    import os
    from sqlalchemy import func, or_
    from app.models import AmbulanceActiveReservation as Reservation, HospitalEmergencyAlert as Alert
    from app.models.ambulance_transfer import AmbulanceTransferReservation as Hold
    from app.services.ambulance_resource_guard import has_transfer_table

    if (os.getenv("AMBULANCE_ENABLE_REGISTERED_DISPATCH", "false").lower() != "true"
            or not hospital.is_active or not hospital_approved(hospital.id)):
        return {}
    query = db.query(Ambulance, Assignment, User, Membership, Latest).select_from(Ambulance).join(
        Assignment, (Assignment.ambulance_id == Ambulance.id) & (Assignment.hospital_id == Ambulance.hospital_id)
    ).join(User, User.id == Assignment.driver_user_id).join(
        Membership, (Membership.hospital_id == Ambulance.hospital_id) & (Membership.user_id == User.id)
    ).join(Latest, Latest.ambulance_id == Ambulance.id).filter(
        Ambulance.hospital_id == hospital.id, Ambulance.is_active.is_(True),
        Ambulance.fleet_status == "OPERATIONAL", User.is_active.is_(True),
        Membership.status == "ACCEPTED", Membership.duty_status == "ON_DUTY",
        Latest.dispatch_id.is_(None),
    )
    if unit_id is not None:
        query = query.filter(Ambulance.id == unit_id)
    for model in ([Reservation, Hold] if has_transfer_table(db) else [Reservation]):
        query = query.filter(~db.query(model).filter(
            or_(model.ambulance_id == Ambulance.id, model.driver_user_id == User.id)).exists())
    normalized = func.replace(func.replace(func.upper(Alert.ambulance_number), " ", ""), "-", "")
    query = query.filter(~db.query(Alert).filter(
        Alert.status == "DISPATCHED", normalized == Ambulance.registration_key).exists())
    return {a.id: u for a, assignment, u, member, fix in query
            if gps_readiness(a, u, assignment, member, fix)["ready"]}
