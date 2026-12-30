import hashlib

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, OperationalError

from app.database import get_db
from app.dependencies import get_current_user

from app.models import (
    User,
    Ambulance,
    HospitalDriverMembership as Membership,
    AmbulanceDriverAssignment as Assignment,
    AmbulanceActiveReservation as Reservation,
    AmbulanceLatestLocation as Latest,
    AmbulanceLocation as Location,
)

from app.models.ambulance import utc_now
from app.services.gps_quality import describe_gps_quality
from app.services.reliable_gps import remember, historical_position

from app.routers.ambulance_drivers import (
    hospital_approved,
    lock_hospital,
    lock_user,
)

from app.utils.response import success_response, error_response
from app.utils.security import verify_password

router = APIRouter(
    prefix="/api/users/driver/gps",
    tags=["Ambulance GPS"],
)

bearer = HTTPBearer(auto_error=False)

MAX_SAMPLE_AGE = 60
MAX_FUTURE_SECONDS = 5
DISPATCH_MAX_AGE = 15
DISPATCH_MAX_ACCURACY = 30
HISTORY_INTERVAL = 15


class GPSUpload(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
    )

    sequence_number: int = Field(
        ge=1,
        le=9223372036854775807,
        strict=True,
    )

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)

    accuracy_m: float = Field(gt=0, le=10000)

    speed_mps: float | None = Field(
        default=None,
        ge=0,
        le=150,
    )

    bearing_deg: float | None = Field(
        default=None,
        ge=0,
        lt=360,
    )

    altitude_m: float | None = Field(
        default=None,
        ge=-1000,
        le=20000,
    )

    captured_at: AwareDatetime
    is_mock: bool = Field(strict=True)


def fail(db, code, message, status=409):

    db.rollback()

    return error_response(
        code, message, status
    )


def tracking_identity(
    credentials,
    assignment,
    membership,
):

    # Bind the tracking identity to the authenticated login
    # and current assignment/duty generation.
    value = (
        f"{credentials.credentials}:"
        f"{assignment.ambulance_id}:"
        f"{assignment.assigned_at.isoformat()}:"
        f"{membership.updated_at.isoformat()}"
    )

    digest = hashlib.sha256(
        value.encode("utf-8")
    ).digest()

    return str(UUID(bytes=digest[:16], version=4))


def location_data(row, now=None):

    now = now or utc_now()

    age = max(
        0,
        (now - row.captured_at).total_seconds(),
        (now - row.received_at).total_seconds(),
    )

    return {
        "ambulance_id": row.ambulance_id,
        "dispatch_id": row.dispatch_id,
        "tracking_session_id": row.tracking_session_id,
        "sequence_number": row.sequence_number,
        "latitude": row.latitude,
        "longitude": row.longitude,
        "accuracy_m": row.accuracy_m,
        "speed_mps": row.speed_mps,
        "bearing_deg": row.bearing_deg,
        "altitude_m": row.altitude_m,
        "captured_at": row.captured_at.isoformat() + "Z",
        "received_at": row.received_at.isoformat() + "Z",
        "age_seconds": round(age, 2),
        "gps_quality": describe_gps_quality(row, now),
        "connectivity": (
            "ONLINE"
            if age <= DISPATCH_MAX_AGE
            else "STALE"
            if age <= MAX_SAMPLE_AGE
            else "OFFLINE"
        ),
        "gps_quality_ready": (
            age <= DISPATCH_MAX_AGE
            and row.accuracy_m <= DISPATCH_MAX_ACCURACY
            and not row.is_mock
        ),
    }


def lock_driver_context(db, user_id):

    reference = db.query(Assignment).filter_by(
        driver_user_id=user_id
    ).first()

    if not reference:
        return None

    hid = reference.hospital_id
    aid = reference.ambulance_id

    hospital = lock_hospital(db, hid)

    if not hospital or not hospital_approved(hid):
        return None

    driver = lock_user(db, user_id)

    if not driver:
        return None

    membership = db.query(Membership).filter_by(
        hospital_id=hid,
        user_id=user_id,
    ).populate_existing().with_for_update().first()

    if (
        not membership
        or membership.status != "ACCEPTED"
        or membership.duty_status != "ON_DUTY"
    ):
        return None

    ambulance = db.query(Ambulance).filter_by(
        id=aid,
        hospital_id=hid,
    ).populate_existing().with_for_update().first()

    if (
        not ambulance
        or not ambulance.is_active
        or ambulance.fleet_status != "OPERATIONAL"
    ):
        return None

    assignment = db.query(Assignment).filter_by(
        ambulance_id=aid,
        hospital_id=hid,
        driver_user_id=user_id,
    ).populate_existing().with_for_update().first()

    if not assignment:
        return None

    return ambulance, assignment, membership



from fastapi import BackgroundTasks

from app.services.ambulance_route_scheduler import (
    schedule_routing,
)


@router.post("/location")
def upload_location(
    routing_background: BackgroundTasks,
    body: GPSUpload,
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
):

    if not credentials:
        return fail(
            db,
            "UNAUTHORIZED",
            "Authenticated login required",
            401,
        )

    if body.is_mock:
        return fail(
            db,
            "MOCK_LOCATION",
            "Mock locations are not accepted",
            422,
        )

    captured = body.captured_at.astimezone(
        timezone.utc
    ).replace(tzinfo=None)

    try:

        context = lock_driver_context(db, user.id)

        if not context:
            return fail(
                db,
                "DRIVER_NOT_AUTHORIZED",
                "Active driver assignment and duty required",
                403,
            )

        ambulance, assignment, membership = context

        now = utc_now()

        age = (now - captured).total_seconds()

        if age > MAX_SAMPLE_AGE:
            return fail(
                db,
                "LOCATION_EXPIRED",
                "Location sample is too old",
                422,
            )

        if age < -MAX_FUTURE_SECONDS:
            return fail(
                db,
                "INVALID_LOCATION_TIME",
                "Location timestamp is in the future",
                422,
            )

        generation = max(
            assignment.assigned_at,
            membership.updated_at,
        )

        captured = captured.replace(microsecond=0)
        now = now.replace(microsecond=0)

        if captured < generation.replace(microsecond=0):
            return fail(
                db,
                "LOCATION_BEFORE_DUTY",
                "Location predates current assignment or duty",
                422,
            )

        session_id = tracking_identity(
            credentials,
            assignment,
            membership,
        )

        reservation = db.query(Reservation).filter_by(
            ambulance_id=ambulance.id
        ).populate_existing().with_for_update().first()

        if reservation and reservation.driver_user_id != user.id:
            return fail(
                db,
                "DRIVER_CONFLICT",
                "Ambulance reserved for another driver",
            )

        dispatch_id = (
            reservation.dispatch_id
            if reservation else None
        )

        latest = db.query(Latest).filter_by(
            ambulance_id=ambulance.id
        ).populate_existing().with_for_update().first()

        if latest:

            same_generation = (
                latest.driver_user_id == user.id
                and latest.assignment_started_at
                    == assignment.assigned_at
                and latest.received_at
                    >= generation.replace(microsecond=0)
            )

            if same_generation:

                if latest.tracking_session_id != session_id:
                    return fail(
                        db,
                        "TRACKING_SESSION_CONFLICT",
                        "Another login owns the tracking session",
                    )

                if body.sequence_number <= latest.sequence_number:
                    return fail(
                        db,
                        "DUPLICATE_OR_OLD_SAMPLE",
                        "Location sequence already processed",
                    )

                if captured <= latest.captured_at:
                    return fail(
                        db,
                        "OUT_OF_ORDER_LOCATION",
                        "Location must be newer than latest sample",
                    )

        values = {
            "driver_user_id": user.id,
            "dispatch_id": dispatch_id,
            "tracking_session_id": session_id,
            "sequence_number": body.sequence_number,
            "latitude": body.latitude,
            "longitude": body.longitude,
            "accuracy_m": body.accuracy_m,
            "speed_mps": body.speed_mps,
            "bearing_deg": body.bearing_deg,
            "altitude_m": body.altitude_m,
            "captured_at": captured,
            "received_at": now,
        }

        if latest is None:

            latest = Latest(
                ambulance_id=ambulance.id,
                assignment_started_at=assignment.assigned_at,
                is_mock=False,
                **values,
            )

            db.add(latest)

        else:

            for key, value in values.items():
                setattr(latest, key, value)

            latest.assignment_started_at = assignment.assigned_at
            latest.is_mock = False

        # Historical samples are stored during active rescue only.

        history_saved = False

        if dispatch_id is not None:

            previous = db.query(Location).filter_by(
                dispatch_id=dispatch_id,
                ambulance_id=ambulance.id,
            ).order_by(
                Location.received_at.desc(),
                Location.id.desc(),
            ).first()

            if (
                previous is None
                or (
                    now - previous.received_at
                ).total_seconds() >= HISTORY_INTERVAL
            ):

                db.add(Location(
                    ambulance_id=ambulance.id,
                    **values,
                ))

                history_saved = True

        remember(db, latest, now)
        db.flush()

        result = location_data(latest, now)
        result["last_reliable_location"] = historical_position(db, latest, now)

        result["history_saved"] = history_saved

        db.commit()

        if dispatch_id is not None:

            routing_background.add_task(
                schedule_routing,
                dispatch_id,
            )

        return success_response(
            result,
            "GPS location accepted",
        )

    except IntegrityError:

        return fail(
            db,
            "GPS_CONFLICT",
            "Location sample conflict",
        )

    except OperationalError as exc:

        db.rollback()

        code = exc.orig.args[0] if exc.orig.args else None

        if code in (1205, 1213, 9007, 8028):
            return error_response(
                "TRANSACTION_RETRY",
                "Retry location update",
                503,
            )

        raise


@router.get("/latest")
def get_latest_location(
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
):

    if not credentials:
        return fail(
            db,
            "UNAUTHORIZED",
            "Authenticated login required",
            401,
        )

    context = lock_driver_context(db, user.id)

    if not context:
        return fail(
            db,
            "DRIVER_NOT_AUTHORIZED",
            "Active driver assignment and duty required",
            403,
        )

    ambulance, assignment, membership = context

    session_id = tracking_identity(
        credentials,
        assignment,
        membership,
    )

    latest = db.query(Latest).filter_by(
        ambulance_id=ambulance.id,
        driver_user_id=user.id,
        tracking_session_id=session_id,
        assignment_started_at=assignment.assigned_at,
    ).first()

    if latest is None:

        db.rollback()

        return success_response({
            "location_available": False,
            "connectivity": "UNAVAILABLE",
            "gps_quality_ready": False,
            "gps_quality": describe_gps_quality(None),
        })

    now = utc_now()
    result = location_data(latest, now)
    result["last_reliable_location"] = historical_position(db, latest, now)

    result["location_available"] = True

    db.rollback()

    return success_response(result)


class GPSRecoveryRequest(GPSUpload):

    password: str = Field(
        min_length=1,
        max_length=72,
        repr=False,
    )


@router.post("/recover")
def recover_tracking_session(
    routing_background: BackgroundTasks,
    body: GPSRecoveryRequest,
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
):

    if not credentials:
        return fail(
            db,
            "UNAUTHORIZED",
            "Authenticated login required",
            401,
        )

    if body.is_mock:
        return fail(
            db,
            "MOCK_LOCATION",
            "Mock locations are not accepted",
            422,
        )

    if len(body.password.encode("utf-8")) > 72:
        return fail(
            db,
            "INVALID_CREDENTIALS",
            "Password verification failed",
            403,
        )

    try:

        context = lock_driver_context(db, user.id)

        if not context:
            return fail(
                db,
                "DRIVER_NOT_AUTHORIZED",
                "Active driver assignment and duty required",
                403,
            )

        ambulance, assignment, membership = context

        driver = lock_user(db, user.id)

        if not driver:
            return fail(
                db,
                "DRIVER_NOT_AUTHORIZED",
                "Driver unavailable",
                403,
            )

        session_id = tracking_identity(
            credentials,
            assignment,
            membership,
        )

        reservation = db.query(Reservation).filter_by(
            ambulance_id=ambulance.id
        ).populate_existing().with_for_update().first()

        if reservation and reservation.driver_user_id != user.id:
            return fail(
                db,
                "DRIVER_CONFLICT",
                "Ambulance reserved for another driver",
            )

        latest = db.query(Latest).filter_by(
            ambulance_id=ambulance.id
        ).populate_existing().with_for_update().first()

        if latest is None:
            return fail(
                db,
                "NO_TRACKING_SESSION",
                "Start a normal GPS upload",
            )

        if latest.driver_user_id != user.id:
            return fail(
                db,
                "TRACKING_OWNER_CHANGED",
                "Current driver assignment required",
            )

        if latest.assignment_started_at != assignment.assigned_at:
            return fail(
                db,
                "ASSIGNMENT_CHANGED",
                "Start tracking under the new assignment",
            )

        if latest.tracking_session_id == session_id:

            result = location_data(latest)

            result["next_sequence_number"] = (
                latest.sequence_number + 1
            )

            result["recovered"] = False

            db.rollback()

            return success_response(
                result,
                "Resume existing tracking session",
            )

        now = utc_now()

        if (
            now - latest.received_at
        ).total_seconds() <= MAX_SAMPLE_AGE:

            return fail(
                db,
                "TRACKING_STILL_ACTIVE",
                "Previous tracking session has not gone offline",
            )

        try:

            verified = verify_password(
                body.password,
                driver.password_hash,
            )

        except (ValueError, TypeError):

            verified = False

        if not verified:
            return fail(
                db,
                "INVALID_CREDENTIALS",
                "Password verification failed",
                403,
            )

        captured = body.captured_at.astimezone(
            timezone.utc
        ).replace(tzinfo=None)

        age = (now - captured).total_seconds()

        if (
            age > DISPATCH_MAX_AGE
            or age < -MAX_FUTURE_SECONDS
        ):
            return fail(
                db,
                "FRESH_LOCATION_REQUIRED",
                "Recovery requires a fresh GPS sample",
                422,
            )

        generation = max(
            assignment.assigned_at,
            membership.updated_at,
        )

        captured = captured.replace(microsecond=0)
        now = now.replace(microsecond=0)

        if (
            captured < generation.replace(microsecond=0)
            or captured <= latest.captured_at
        ):
            return fail(
                db,
                "OUT_OF_ORDER_LOCATION",
                "Recovery requires a newer GPS sample",
                409,
            )

        if body.sequence_number != 1:
            return fail(
                db,
                "INVALID_RECOVERY_SEQUENCE",
                "New tracking session must start at sequence 1",
                422,
            )

        dispatch_id = (
            reservation.dispatch_id
            if reservation else None
        )

        values = {
            "driver_user_id": user.id,
            "dispatch_id": dispatch_id,
            "tracking_session_id": session_id,
            "sequence_number": 1,
            "latitude": body.latitude,
            "longitude": body.longitude,
            "accuracy_m": body.accuracy_m,
            "speed_mps": body.speed_mps,
            "bearing_deg": body.bearing_deg,
            "altitude_m": body.altitude_m,
            "captured_at": captured,
            "received_at": now,
        }

        for key, value in values.items():
            setattr(latest, key, value)

        latest.is_mock = False
        latest.assignment_started_at = assignment.assigned_at

        if dispatch_id is not None:

            db.add(Location(
                ambulance_id=ambulance.id,
                **values,
            ))

        remember(db, latest, now)
        db.flush()

        result = location_data(latest, now)
        result["last_reliable_location"] = historical_position(db, latest, now)

        result["recovered"] = True
        result["next_sequence_number"] = 2

        db.commit()

        if dispatch_id is not None:

            routing_background.add_task(
                schedule_routing,
                dispatch_id,
            )

        return success_response(
            result,
            "Tracking session recovered",
        )

    except IntegrityError:

        return fail(
            db,
            "GPS_RECOVERY_CONFLICT",
            "Tracking recovery conflict",
        )

    except OperationalError as exc:

        db.rollback()

        code = exc.orig.args[0] if exc.orig.args else None

        if code in (1205, 1213, 9007, 8028):
            return error_response(
                "TRANSACTION_RETRY",
                "Retry tracking recovery",
                503,
            )

        raise
