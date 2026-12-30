from datetime import timedelta, timezone
from app.services.ambulance_route_tracking import route_snapshot

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.database import get_db

from app.dependencies import (
    get_current_user,
    get_current_hospital,
)

from app.models import (
    User,
    Hospital,
    Vehicle,
    Accident,
    EmergencyContact,
    Ambulance,
    AmbulanceDispatch as Dispatch,
    AmbulanceActiveReservation as Reservation,
    AmbulanceLatestLocation as Latest,
    AmbulanceLocation as Location,
    AmbulanceDriverAssignment as Assignment,
    HospitalDriverMembership as Membership,
)

from app.models.ambulance import utc_now

from app.routers.ambulance_drivers import hospital_approved
from app.utils.response import success_response, error_response

router = APIRouter(tags=["Ambulance Tracking"])


def not_found():

    response = error_response(
        "NOT_FOUND",
        "Active rescue not found",
        404,
    )

    response.headers["Cache-Control"] = "no-store"

    return response


def protected_response(data):

    response = success_response(data)

    response.headers["Cache-Control"] = "no-store"

    return response


def active_dispatch(db, dispatch_id):

    return db.query(Dispatch).join(
        Reservation,
        Reservation.dispatch_id == Dispatch.id,
    ).filter(
        Dispatch.id == dispatch_id,
    ).first()


def resolve_rescue(db, requested):
    """Follow only an unbroken, unambiguous same-incident replacement lineage."""
    original = db.get(Dispatch, requested)
    if original is None:
        return None
    active = db.query(Dispatch).join(
        Reservation, Reservation.dispatch_id == Dispatch.id
    ).filter(
        Reservation.accident_id == original.accident_id,
        Dispatch.accident_id == original.accident_id,
        Dispatch.alert_id == original.alert_id,
        Dispatch.hospital_id == original.hospital_id,
        Dispatch.ambulance_id == Reservation.ambulance_id,
        Dispatch.driver_user_id == Reservation.driver_user_id,
        Dispatch.status.notin_(("REPLACED", "CANCELLED", "COMPLETED")),
    ).first()
    if active is None or active.id == requested:
        return active
    if original.status != "REPLACED" or active.id <= requested:
        return None
    children = {}
    for row in db.query(Dispatch).filter_by(accident_id=original.accident_id):
        if row.replaced_dispatch_id is not None:
            children.setdefault(row.replaced_dispatch_id, []).append(row)
    cursor = original
    while cursor.id != active.id:
        links = children.get(cursor.id, [])
        if cursor.status != "REPLACED" or len(links) != 1:
            return None
        child = links[0]
        if (child.id <= cursor.id or child.id > active.id or
                child.alert_id != original.alert_id or child.hospital_id != original.hospital_id):
            return None
        cursor = child
    return active


def can_track_user(db, dispatch, user_id):

    owner = db.query(Vehicle.user_id).join(
        Accident,
        Accident.vehicle_id == Vehicle.id,
    ).filter(
        Accident.id == dispatch.accident_id,
    ).scalar()

    if owner is None:
        return False

    if owner == user_id:
        return True

    paired = db.query(
        EmergencyContact.id
    ).filter(
        EmergencyContact.user_id == owner,
        EmergencyContact.contact_user_id == user_id,
        EmergencyContact.status == "ACCEPTED",
        EmergencyContact.paired_at.isnot(None),
    ).first()

    return paired is not None


def can_track_hospital(dispatch, hospital):

    return (
        hospital.is_active
        and hospital_approved(hospital.id)
        and hospital.id in (
            dispatch.hospital_id,
            dispatch.receiving_hospital_id,
        )
    )


def public_location(row, live):

    now = utc_now()

    age = max(
        0,
        (now - row.captured_at).total_seconds(),
        (now - row.received_at).total_seconds(),
    )

    connectivity = (
        "ONLINE"
        if live and age <= 15
        else "STALE"
        if live and age <= 60
        else "OFFLINE"
    )

    return {
        "latitude": row.latitude,
        "longitude": row.longitude,
        "accuracy_m": row.accuracy_m,
        "speed_mps": row.speed_mps,
        "bearing_deg": row.bearing_deg,
        "captured_at": row.captured_at.isoformat() + "Z",
        "received_at": row.received_at.isoformat() + "Z",
        "age_seconds": round(age, 2),
        "connectivity": connectivity,
        "is_live": connectivity == "ONLINE",
        "source": (
            "LATEST_GPS"
            if live
            else "LAST_KNOWN_RESCUE_GPS"
        ),
    }


def tracking_snapshot(db, dispatch, requested_id=None):

    ambulance = db.get(
        Ambulance,
        dispatch.ambulance_id,
    )

    assignment = db.query(Assignment).filter_by(
        ambulance_id=dispatch.ambulance_id,
        hospital_id=dispatch.hospital_id,
        driver_user_id=dispatch.driver_user_id,
    ).first()

    membership = db.query(Membership).filter_by(
        hospital_id=dispatch.hospital_id,
        user_id=dispatch.driver_user_id,
    ).first()

    driver = db.get(
        User,
        dispatch.driver_user_id,
    )

    hospital = db.get(
        Hospital,
        dispatch.hospital_id,
    )

    latest = db.query(Latest).filter_by(
        ambulance_id=dispatch.ambulance_id,
        driver_user_id=dispatch.driver_user_id,
        dispatch_id=dispatch.id,
    ).first()

    authorized = (
        assignment is not None
        and membership is not None
        and membership.status == "ACCEPTED"
        and membership.duty_status == "ON_DUTY"
        and driver is not None
        and driver.is_active
        and hospital is not None
        and hospital.is_active
        and hospital_approved(hospital.id)
        and ambulance is not None
        and ambulance.is_active
        and ambulance.fleet_status == "OPERATIONAL"
    )

    location = None

    if latest and authorized:

        generation = max(
            assignment.assigned_at,
            membership.updated_at,
            dispatch.assigned_at,
        ).replace(microsecond=0)

        if (
            latest.assignment_started_at
            == assignment.assigned_at
            and latest.captured_at >= generation
            and latest.received_at >= generation
            and latest.captured_at <= utc_now() + timedelta(seconds=5)
            and latest.received_at <= utc_now()
            and latest.tracking_session_id
            and latest.sequence_number > 0
            and not latest.is_mock
        ):

            location = public_location(
                latest,
                live=True,
            )

    if location is None:

        historical = db.query(Location).filter_by(
            dispatch_id=dispatch.id,
            ambulance_id=dispatch.ambulance_id,
            driver_user_id=dispatch.driver_user_id,
        ).order_by(
            Location.received_at.desc(),
            Location.id.desc(),
        ).first()

        if historical:
            location = public_location(
                historical,
                live=False,
            )

    snapshot = {
        "dispatch_id": dispatch.id,
        "accident_id": dispatch.accident_id,
        "status": dispatch.status,
        "revision": dispatch.revision,
        "ambulance": {
            "id": dispatch.ambulance_id,
            "registration_number": (
                ambulance.registration_number
                if ambulance else None
            ),
            "type": (
                ambulance.ambulance_type
                if ambulance else None
            ),
        },
        "receiving_hospital_id": (
            dispatch.receiving_hospital_id
        ),
        "location_available": location is not None,
        "location": location,
        "connectivity": (
            location["connectivity"]
            if location else "UNAVAILABLE"
        ),

        # Routing and ETA will be added separately.
        "eta_seconds": None,
        "route_available": False,

        "server_time": utc_now().isoformat() + "Z",
        "snapshot_ms": int(utc_now().replace(tzinfo=timezone.utc).timestamp() * 1000),
    }


    snapshot.update(
        route_snapshot(
            db,
            dispatch,
            location_is_live=(
                snapshot.get("connectivity") == "ONLINE"
                and bool(
                    snapshot.get("location")
                    and snapshot["location"].get("is_live")
                )
            ),
            now=utc_now(),
        )
    )

    if requested_id is not None:
        snapshot["requested_dispatch_id"] = requested_id
        snapshot["patient_picked_up"] = dispatch.picked_up_at is not None
    return snapshot


@router.get(
    "/api/hospitals/dispatches/{dispatch_id}/tracking"
)
def hospital_tracking(
    dispatch_id: int,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    dispatch = resolve_rescue(db, dispatch_id)

    if (
        not dispatch
        or not can_track_hospital(dispatch, hospital)
    ):
        return not_found()

    snapshot = tracking_snapshot(db, dispatch, dispatch_id)
    from app.services.assisted_rescue_policy import enabled as assisted_enabled
    snapshot["assisted_rescue_enabled"] = assisted_enabled() and hospital.id == dispatch.hospital_id
    if snapshot["assisted_rescue_enabled"]:
        snapshot["assisted_driver_user_id"] = dispatch.driver_user_id
    return protected_response(snapshot)


@router.get(
    "/api/users/rescues/{dispatch_id}/tracking"
)
def user_tracking(
    dispatch_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    dispatch = resolve_rescue(db, dispatch_id)

    if (
        not dispatch
        or not can_track_user(db, dispatch, user.id)
    ):
        return not_found()

    return protected_response(
        tracking_snapshot(db, dispatch, dispatch_id)
    )


@router.get(
    "/api/users/accidents/{accident_id}/rescue"
)
def find_active_rescue(
    accident_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    dispatch = db.query(Dispatch).join(
        Reservation,
        Reservation.dispatch_id == Dispatch.id,
    ).filter(
        Dispatch.accident_id == accident_id,
    ).first()

    if (
        not dispatch
        or not can_track_user(db, dispatch, user.id)
    ):
        return not_found()

    return protected_response(
        tracking_snapshot(db, dispatch)
    )



def can_track_driver(db, dispatch, user):

    if (
        dispatch is None
        or dispatch.driver_user_id != user.id
    ):

        return False

    ambulance = db.get(
        Ambulance,
        dispatch.ambulance_id,
    )

    assignment = db.get(
        Assignment,
        dispatch.ambulance_id,
    )

    hospital = db.get(
        Hospital,
        dispatch.hospital_id,
    )

    membership = db.query(
        Membership
    ).filter_by(
        hospital_id=dispatch.hospital_id,
        user_id=user.id,
    ).first()

    if (

        not user.is_active

        or ambulance is None

        or not ambulance.is_active

        or ambulance.fleet_status != "OPERATIONAL"

        or ambulance.hospital_id != dispatch.hospital_id

        or hospital is None

        or not hospital.is_active

        or not hospital_approved(hospital.id)

        or assignment is None

        or assignment.driver_user_id != user.id

        or assignment.hospital_id != hospital.id

        or membership is None

        or membership.status != "ACCEPTED"

        or membership.duty_status != "ON_DUTY"

    ):

        return False

    return True


@router.get("/api/users/driver/dispatches/{dispatch_id}/navigation")
def driver_navigation(
    dispatch_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    dispatch = active_dispatch(
        db,
        dispatch_id,
    )

    if not can_track_driver(
        db,
        dispatch,
        user,
    ):

        return not_found()

    return protected_response(
        tracking_snapshot(
            db,
            dispatch,
        )
    )


from typing import Literal

from fastapi import BackgroundTasks

from pydantic import BaseModel, ConfigDict, Field

from sqlalchemy.exc import SQLAlchemyError

from app.services.ambulance_lifecycle import (
    LifecycleError,
)

from app.services.ambulance_lifecycle_store import (
    apply_driver_action,
)

from app.services.ambulance_route_scheduler import (
    schedule_routing,
)

from app.services.ambulance_route_tracking import (
    navigation_leg,
)


class DriverRescueAction(BaseModel):

    model_config = ConfigDict(
        extra="forbid"
    )

    action: Literal[
        "ACCEPT_RESCUE",
        "ARRIVE_AT_VICTIM",
        "PICK_UP_PATIENT",
        "START_HOSPITAL_TRANSPORT",
        "ARRIVE_AT_HOSPITAL",
        "REQUEST_HANDOVER",
    ]

    expected_revision: int = Field(
        strict=True,
        ge=1,
        le=2147483647,
    )


@router.post("/api/users/driver/dispatches/{dispatch_id}/actions")
def driver_rescue_action(
    dispatch_id: int,
    body: DriverRescueAction,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    driver_id = user.id

    # End the authentication read transaction.
    # The lifecycle service owns its write transaction.

    db.rollback()

    try:

        result = apply_driver_action(

            db,

            dispatch_id,

            driver_id,

            body.action,

            body.expected_revision,
        )

    except LifecycleError as exc:

        code = str(exc)

        if code in {

            "RESCUE_UNAVAILABLE",

            "DRIVER_NOT_AUTHORIZED",

            "RESERVATION_UNAVAILABLE",

        }:

            return not_found()

        return error_response(

            code=code,

            message=(
                code.replace("_", " ").capitalize()
            ),

            status_code=409,
        )

    except SQLAlchemyError:

        db.rollback()

        return error_response(

            code="DATABASE_UNAVAILABLE",

            message=(
                "Unable to confirm rescue action. "
                "Refresh rescue status before retrying."
            ),

            status_code=503,
        )

    result["navigation_leg"] = navigation_leg(
        result["status"]
    )

    # Routing runs only after successful commit.

    if result["navigation_leg"] is not None:

        background.add_task(

            schedule_routing,

            result["dispatch_id"],
        )

    return protected_response(result)


from app.services.ambulance_lifecycle_store import (
    confirm_handover,
)


class AssistedArrivalConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["ARRIVE_AT_VICTIM", "ARRIVE_AT_HOSPITAL"]
    expected_revision: int = Field(strict=True, ge=1, le=2147483647)
    expected_driver_user_id: int = Field(strict=True, gt=0)
    driver_contact_confirmed: bool = Field(strict=True)
    reason: str = Field(min_length=10, max_length=500)


@router.post("/api/hospitals/dispatches/{dispatch_id}/confirm-assisted-arrival")
def hospital_assisted_arrival(
    dispatch_id: int,
    body: AssistedArrivalConfirmation,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):
    hospital_id = hospital.id
    # Reject unrelated hospitals before exposing any state or GPS errors.
    if not db.query(Dispatch.id).filter_by(id=dispatch_id, hospital_id=hospital_id).first():
        db.rollback()
        return not_found()
    db.rollback()
    try:
        result = apply_driver_action(
            db, dispatch_id, body.expected_driver_user_id, body.action,
            body.expected_revision, assisted_hospital_id=hospital_id,
            assisted_reason=body.reason, driver_contact_confirmed=body.driver_contact_confirmed,
        )
    except LifecycleError as exc:
        code = str(exc)
        if code in {"RESCUE_UNAVAILABLE", "DRIVER_NOT_AUTHORIZED", "RESERVATION_UNAVAILABLE"}:
            return not_found()
        return error_response(code=code, message=code.replace("_", " ").capitalize(), status_code=409)
    except SQLAlchemyError:
        db.rollback()
        return error_response(code="DATABASE_UNAVAILABLE", message="Refresh rescue before retrying", status_code=503)
    return protected_response(result)


class HospitalHandoverConfirmation(BaseModel):

    model_config = ConfigDict(
        extra="forbid"
    )

    expected_revision: int = Field(
        strict=True,
        ge=1,
        le=2147483647,
    )


@router.post("/api/hospitals/dispatches/{dispatch_id}/confirm-handover")
def hospital_confirm_handover(
    dispatch_id: int,
    body: HospitalHandoverConfirmation,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    hospital_id = hospital.id

    db.rollback()

    try:

        result = confirm_handover(

            db,

            dispatch_id,

            hospital_id,

            body.expected_revision,
        )

    except LifecycleError as exc:

        code = str(exc)

        if code == "RESCUE_UNAVAILABLE":

            return not_found()

        return error_response(

            code=code,

            message=(
                code.replace("_", " ").capitalize()
            ),

            status_code=409,
        )

    except SQLAlchemyError:

        db.rollback()

        return error_response(

            code="DATABASE_UNAVAILABLE",

            message=(
                "Unable to confirm handover. "
                "Refresh rescue status before retrying."
            ),

            status_code=503,
        )

    return protected_response(result)


class DriverProblemReport(BaseModel):

    model_config = ConfigDict(
        extra="forbid"
    )

    problem_type: Literal[
        "BREAKDOWN",
        "AMBULANCE_ACCIDENT",
    ]

    expected_revision: int = Field(
        strict=True,
        ge=1,
        le=2147483647,
    )

    details: str = Field(
        default="",
        max_length=500,
    )


@router.post("/api/users/driver/dispatches/{dispatch_id}/report-problem")
def driver_report_problem(
    dispatch_id: int,
    body: DriverProblemReport,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    driver_id = user.id

    db.rollback()

    try:

        result = apply_driver_action(

            db,

            dispatch_id,

            driver_id,

            "REPORT_PROBLEM",

            body.expected_revision,

            problem_type=body.problem_type,

            problem_details=body.details,
        )

    except LifecycleError as exc:

        code = str(exc)

        if code in {

            "RESCUE_UNAVAILABLE",

            "DRIVER_NOT_AUTHORIZED",

            "RESERVATION_UNAVAILABLE",
        }:

            return not_found()

        return error_response(

            code=code,

            message=(
                code.replace("_", " ").capitalize()
            ),

            status_code=409,
        )

    except SQLAlchemyError:

        db.rollback()

        return error_response(

            code="DATABASE_UNAVAILABLE",

            message=(
                "Unable to confirm problem report. "
                "Refresh rescue status before retrying."
            ),

            status_code=503,
        )

    return protected_response(result)
