import math
import json
import os

from uuid import UUID
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, OperationalError

from app.database import get_db
from app.dependencies import get_current_user, get_current_hospital, user_bearer

from app.models import (
    User,
    Hospital,
    Accident,
    HospitalEmergencyAlert,
    Ambulance,
    HospitalDriverMembership as Membership,
    AmbulanceDriverAssignment as Assignment,
    AmbulanceDispatch as Dispatch,
    AmbulanceActiveReservation as Reservation,
    AmbulanceStatusHistory as History,
)

from app.models.ambulance import utc_now

from app.routers.ambulance_drivers import (
    hospital_approved,
    lock_hospital,
    lock_user,
)

from app.services.ambulance_reservations import active_reservation

from app.services.ambulance_resource_guard import (
    transfer_resource_is_busy, has_transfer_table,
)

from app.utils.response import success_response, error_response

from app.services.assisted_rescue_policy import (
    enabled as assisted_enabled, valid_attestation, gps_failure_allows_assistance,
)
from app.models import AmbulanceLatestLocation as Latest

router = APIRouter(tags=["Ambulance Dispatch"])


class AssistedDispatchConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_driver_user_id: int = Field(gt=0, strict=True)
    driver_contact_confirmed: bool = Field(strict=True)
    reason: str = Field(min_length=10, max_length=500)


class DispatchRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    ambulance_id: int = Field(gt=0, strict=True)
    request_id: UUID
    assisted: AssistedDispatchConfirmation | None = None


def fail(db, code, message, status=409):

    db.rollback()
    return error_response(code, message, status)


def dispatch_data(dispatch):

    return {
        "id": dispatch.id,
        "replaced_dispatch_id": dispatch.replaced_dispatch_id,
        "accident_id": dispatch.accident_id,
        "alert_id": dispatch.alert_id,
        "hospital_id": dispatch.hospital_id,
        "receiving_hospital_id": dispatch.receiving_hospital_id,
        "ambulance_id": dispatch.ambulance_id,
        "driver_user_id": dispatch.driver_user_id,
        "request_id": dispatch.request_id,
        "status": dispatch.status,
        "revision": dispatch.revision,
        "victim_latitude": dispatch.victim_latitude,
        "victim_longitude": dispatch.victim_longitude,
        "victim_location_at": dispatch.victim_location_at,
        "victim_accuracy_m": dispatch.victim_accuracy_m,
        "assigned_at": dispatch.assigned_at,
        "accepted_at": dispatch.accepted_at,
        "picked_up_at": dispatch.picked_up_at,
        "completed_at": dispatch.completed_at,
        "updated_at": dispatch.updated_at,
    }


def gps_ready(db, ambulance, driver):

    import os

    from app.services.ambulance_readiness import evaluate_readiness

    if os.getenv(
        "AMBULANCE_ENABLE_REGISTERED_DISPATCH",
        "false",
    ).lower() != "true":
        return False

    return evaluate_readiness(
        db, ambulance, driver
    )["ready"]


def valid_location(latitude, longitude):

    return (
        latitude is not None
        and longitude is not None
        and math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    )


def replay_dispatch(db, request_id, hospital_id, alert_id, ambulance_id, assisted=None):

    existing = db.query(Dispatch).filter_by(
        request_id=request_id
    ).populate_existing().with_for_update().first()

    if not existing:
        return None

    if (
        existing.hospital_id != hospital_id
        or existing.alert_id != alert_id
        or existing.ambulance_id != ambulance_id
    ):
        return fail(
            db,
            "REQUEST_CONFLICT",
            "Request identifier already used",
        )

    first = db.query(History).filter_by(dispatch_id=existing.id, revision=1).first()
    recorded = json.loads(first.reason) if first and first.reason else {}
    expected = assisted.model_dump() if assisted is not None else None
    if expected is not None:
        expected["reason"] = expected["reason"].strip()
    if recorded.get("assisted_dispatch") != expected or existing.replaced_dispatch_id is not None:
        return fail(db, "REQUEST_CONFLICT", "Request identifier already used")

    result = dispatch_data(existing)

    db.rollback()

    return success_response(
        result,
        "Dispatch already recorded",
    )


@router.post(
    "/api/hospitals/alerts/{alert_id}/dispatch-registered",
    status_code=201,
)
def create_dispatch(
    alert_id: int,
    body: DispatchRequest,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    hid = hospital.id
    aid = body.ambulance_id
    rid = str(body.request_id)
    assisted = body.assisted
    if assisted is not None and not valid_attestation(assisted.reason, assisted.driver_contact_confirmed):
        return fail(db, "ASSISTED_CONFIRMATION_REQUIRED", "Confirm driver contact and provide a reason", 422)

    if not hospital_approved(hid):
        return fail(
            db,
            "HOSPITAL_NOT_VERIFIED",
            "Hospital authorization unavailable",
            403,
        )

    reference = db.query(HospitalEmergencyAlert).filter_by(
        id=alert_id,
        hospital_id=hid,
    ).first()

    if not reference:
        return fail(
            db,
            "NOT_FOUND",
            "Emergency alert not found",
            404,
        )

    accident_id = reference.accident_id

    try:

        # Parent incident is always locked first.

        accident = db.query(Accident).filter_by(
            id=accident_id
        ).populate_existing().with_for_update().first()

        if not accident:
            return fail(
                db,
                "NOT_FOUND",
                "Accident not found",
                404,
            )

        alert = db.query(HospitalEmergencyAlert).filter_by(
            id=alert_id,
            hospital_id=hid,
            accident_id=accident.id,
        ).populate_existing().with_for_update().first()

        if not alert:
            return fail(
                db,
                "NOT_FOUND",
                "Emergency alert not found",
                404,
            )

        hospital = lock_hospital(db, hid)

        if not hospital or not hospital_approved(hid):
            return fail(
                db,
                "HOSPITAL_NOT_VERIFIED",
                "Hospital authorization unavailable",
                403,
            )

        replay = replay_dispatch(
            db, rid, hid, alert_id, aid, assisted
        )

        if replay is not None:
            return replay

        if (
            alert.status != "PENDING"
            or accident.status not in ("pending", "emergency_sent")
        ):
            return fail(
                db,
                "INVALID_STATE",
                "Emergency is no longer pending",
            )

        if not valid_location(
            accident.latitude,
            accident.longitude,
        ):
            return fail(
                db,
                "LOCATION_UNAVAILABLE",
                "Confirm the victim location before GPS dispatch",
            )

        reference_assignment = db.query(Assignment).filter_by(
            ambulance_id=aid,
            hospital_id=hid,
        ).first()

        if not reference_assignment:
            return fail(
                db,
                "NO_DRIVER",
                "No authorized driver assigned",
            )

        uid = reference_assignment.driver_user_id

        driver = lock_user(db, uid)

        if not driver:
            return fail(
                db,
                "DRIVER_INACTIVE",
                "Driver unavailable",
            )

        member = db.query(Membership).filter_by(
            hospital_id=hid,
            user_id=uid,
        ).populate_existing().with_for_update().first()

        if (
            not member
            or member.status != "ACCEPTED"
            or member.duty_status != "ON_DUTY"
        ):
            return fail(
                db,
                "DRIVER_NOT_READY",
                "Authorized driver must be on duty",
            )

        ambulance = db.query(Ambulance).filter_by(
            id=aid,
            hospital_id=hid,
        ).populate_existing().with_for_update().first()

        if not ambulance:
            return fail(
                db,
                "NOT_FOUND",
                "Ambulance not found",
                404,
            )

        if (
            not ambulance.is_active
            or ambulance.fleet_status != "OPERATIONAL"
        ):
            return fail(
                db,
                "AMBULANCE_UNAVAILABLE",
                "Ambulance is not operational",
            )

        assignment = db.query(Assignment).filter_by(
            ambulance_id=aid,
            hospital_id=hid,
            driver_user_id=uid,
        ).populate_existing().with_for_update().first()

        if not assignment:
            return fail(
                db,
                "ASSIGNMENT_CHANGED",
                "Driver assignment has changed",
            )

        if transfer_resource_is_busy(
            db,
            ambulance_id=aid,
            driver_user_id=uid,
        ):

            return fail(
                db,
                "TRANSFER_RESOURCE_BUSY",
                "Ambulance or driver reserved for patient transfer",
            )

        if active_reservation(
            db,
            accident_id=accident.id,
            ambulance_id=aid,
            driver_user_id=uid,
        ):
            return fail(
                db,
                "RESOURCE_BUSY",
                "Accident, ambulance or driver already reserved",
            )

        # Check legacy dispatch conflicts as well.

        from sqlalchemy import func

        normalized = func.replace(
            func.replace(
                func.upper(
                    HospitalEmergencyAlert.ambulance_number
                ),
                " ",
                "",
            ),
            "-",
            "",
        )

        legacy = db.query(
            HospitalEmergencyAlert.id
        ).filter(
            HospitalEmergencyAlert.status == "DISPATCHED",
            normalized == ambulance.registration_key,
        ).with_for_update().first()

        if legacy:
            return fail(
                db,
                "AMBULANCE_BUSY",
                "Ambulance has an existing emergency",
            )

        if assisted is None:
            if not gps_ready(db, ambulance, driver):
                return fail(db, "GPS_NOT_READY", "Fresh authenticated ambulance GPS is required")
            audit_reason = None
        else:
            if (not assisted_enabled() or
                    os.getenv("AMBULANCE_ENABLE_REGISTERED_DISPATCH", "false").lower() != "true"):
                return fail(db, "ASSISTED_RESCUE_DISABLED", "Assisted rescue unavailable", 503)
            if assisted.expected_driver_user_id != uid:
                return fail(db, "ASSIGNMENT_CHANGED", "Confirm the current driver again")
            from app.services.ambulance_readiness import evaluate_readiness
            readiness = evaluate_readiness(db, ambulance, driver)
            fix = db.get(Latest, aid, populate_existing=True, with_for_update=True)
            if readiness["ready"]:
                return fail(db, "NORMAL_DISPATCH_AVAILABLE", "Use normal GPS dispatch")
            if ((fix is not None and fix.dispatch_id is not None) or not
                    gps_failure_allows_assistance(readiness["reason"], fix)):
                return fail(db, "ASSISTED_DISPATCH_NOT_ALLOWED", "Resolve GPS identity or resource conflict")
            confirmation = assisted.model_dump()
            confirmation["reason"] = confirmation["reason"].strip()
            audit_reason = json.dumps({"assisted_dispatch": confirmation,
                                       "gps_failure": readiness["reason"],
                                       "verification": "HOSPITAL_RECORDED_DRIVER_CONTACT"})

        now = utc_now().replace(microsecond=0)

        dispatch = Dispatch(
            accident_id=accident.id,
            alert_id=alert.id,
            hospital_id=hid,
            receiving_hospital_id=hid,
            ambulance_id=aid,
            driver_user_id=uid,
            request_id=rid,
            status="ASSIGNED",
            revision=1,
            victim_latitude=accident.latitude,
            victim_longitude=accident.longitude,

            # Exact GPS capture time and accuracy are not
            # available in the current accident model.
            victim_location_at=None,
            victim_accuracy_m=None,

            assigned_at=now,
        )

        db.add(dispatch)
        db.flush()

        db.add(Reservation(
            dispatch_id=dispatch.id,
            accident_id=accident.id,
            ambulance_id=aid,
            driver_user_id=uid,
        ))

        db.add(History(
            dispatch_id=dispatch.id,
            previous_status=None,
            new_status="ASSIGNED",
            actor_type="HOSPITAL",
            actor_hospital_id=hid,
            revision=1,
            reason=audit_reason,
        ))

        alert.status = "DISPATCHED"
        alert.ambulance_number = ambulance.registration_number
        alert.driver_name = driver.full_name
        alert.driver_phone = driver.phone_number

        # No fabricated ETA.
        alert.eta_minutes = None
        alert.dispatched_at = now

        accident.status = "ambulance_dispatched"

        db.query(HospitalEmergencyAlert).filter(
            HospitalEmergencyAlert.accident_id == accident.id,
            HospitalEmergencyAlert.id != alert.id,
            HospitalEmergencyAlert.status == "PENDING",
        ).update(
            {"status": "ASSIGNED_ELSEWHERE"},
            synchronize_session=False,
        )

        db.flush()

        result = dispatch_data(dispatch)

        db.commit()

        return success_response(
            result,
            "Ambulance reserved successfully",
            201,
        )

    except IntegrityError:

        db.rollback()

        replay = replay_dispatch(
            db, rid, hid, alert_id, aid, assisted
        )

        if replay is not None:
            return replay

        return fail(
            db,
            "DISPATCH_CONFLICT",
            "Emergency reservation conflict",
        )

    except OperationalError as exc:

        db.rollback()

        code = exc.orig.args[0] if exc.orig.args else None

        if code in (1205, 1213, 9007, 8028):
            return fail(
                db,
                "TRANSACTION_RETRY",
                "Retry using the same request identifier",
                503,
            )

        raise


@router.get("/api/hospitals/dispatches")
def list_dispatches(
    active_only: bool = True,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    query = db.query(Dispatch).filter_by(
        hospital_id=hospital.id
    )

    if active_only:
        query = query.join(
            Reservation,
            Reservation.dispatch_id == Dispatch.id,
        )

    rows = query.order_by(
        Dispatch.id.desc()
    ).limit(100).all()

    return success_response([
        dispatch_data(row) for row in rows
    ])


@router.get("/api/users/driver/dispatches/active")
def driver_active_dispatch(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    row = db.query(Dispatch).join(
        Reservation,
        Reservation.dispatch_id == Dispatch.id,
    ).filter(
        Reservation.driver_user_id == user.id
    ).first()

    transfer = None
    if row is None and transfer_schema_enabled():
        hold = db.query(TransferHold).filter_by(driver_user_id=user.id).first()
        if hold is not None:
            try:
                ctx = transfer_context(db, hold.transfer_id, driver_id=user.id)
                active = ctx["transfer"]
                if active.status not in ("CANCELLED", "COMPLETED"):
                    transfer = {"id": active.id, "status": active.status, "revision": active.revision}
            except Exception as exc:
                return transfer_error(db, exc)
    return success_response({
        "transfer": transfer,
        "active": row is not None,
        "dispatch": dispatch_data(row) if row else None,
    })


class ReplacementRequest(BaseModel):
    expected_driver_user_id: int | None = Field(None, gt=0, strict=True)

    model_config = ConfigDict(extra="forbid")

    ambulance_id: int = Field(gt=0, strict=True)

    expected_revision: int = Field(gt=0, strict=True)

    request_id: UUID


@router.post(
    "/api/hospitals/dispatches/{dispatch_id}/replace-before-pickup",
    status_code=201,
)
def replace_before_pickup(
    dispatch_id: int,
    body: ReplacementRequest,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    import os
    import json
    from sqlalchemy import func

    hid = hospital.id

    aid = body.ambulance_id

    rid = str(body.request_id)

    def lock(model, **identity):

        return db.query(model).filter_by(
            **identity
        ).populate_existing().with_for_update().first()

    def replay():

        existing = lock(
            Dispatch,
            request_id=rid,
        )

        if existing is None:
            return None

        if (
            existing.hospital_id != hid
            or existing.replaced_dispatch_id != dispatch_id
            or body.expected_driver_user_id not in (None, existing.driver_user_id)
            or not replacement_matches(db, existing, body.expected_revision)
            or existing.ambulance_id != aid
        ):

            return fail(
                db,
                "REQUEST_CONFLICT",
                "Request identifier already used",
            )

        result = dispatch_data(existing)

        result["replaced_dispatch_id"] = dispatch_id

        db.rollback()

        return success_response(
            result,
            "Replacement already recorded",
        )

    if (
        os.getenv(
            "AMBULANCE_ENABLE_REPLACEMENT",
            "false",
        ).lower() != "true"
        or os.getenv(
            "AMBULANCE_ENABLE_REGISTERED_DISPATCH",
            "false",
        ).lower() != "true"
    ):

        return fail(
            db,
            "REPLACEMENT_DISABLED",
            "Ambulance replacement is not enabled",
            503,
        )

    if not hospital_approved(hid):

        return fail(
            db,
            "HOSPITAL_NOT_VERIFIED",
            "Hospital authorization unavailable",
            403,
        )

    reference = db.query(Dispatch).filter_by(
        id=dispatch_id,
        hospital_id=hid,
    ).first()

    if reference is None:

        return fail(
            db,
            "NOT_FOUND",
            "Rescue unavailable",
            404,
        )

    incident_id = reference.accident_id

    alert_id = reference.alert_id

    try:

        accident = lock(
            Accident,
            id=incident_id,
        )

        alert = lock(
            HospitalEmergencyAlert,
            id=alert_id,
            hospital_id=hid,
            accident_id=incident_id,
        )

        owner = lock_hospital(db, hid)

        if (
            accident is None
            or alert is None
            or owner is None
            or not owner.is_active
            or not hospital_approved(hid)
        ):

            return fail(
                db,
                "NOT_FOUND",
                "Rescue unavailable",
                404,
            )

        original = lock(
            Dispatch,
            id=dispatch_id,
            hospital_id=hid,
            accident_id=incident_id,
            alert_id=alert_id,
        )

        if original is None:

            return fail(
                db,
                "NOT_FOUND",
                "Rescue unavailable",
                404,
            )

        result = replay()

        if result is not None:
            return result

        if (
            original.status != "ASSISTANCE_REQUIRED"
            or original.revision != body.expected_revision
        ):

            return fail(
                db,
                "REVISION_OR_STATE_CONFLICT",
                "Refresh current rescue status",
            )

        if has_transfer_table(db) and lock_row(db, TransferHold, original_dispatch_id=original.id):
            return fail(db, "TRANSFER_RESOURCE_BUSY", "Resolve the active transfer first")

        if original.picked_up_at is not None:

            return fail(
                db,
                "PATIENT_TRANSFER_REQUIRED",
                "Patient pickup already recorded. "
                "Physical transfer workflow required.",
            )

        if (
            original.hospital_arrived_at is not None
            or original.handover_at is not None
            or original.completed_at is not None
            or original.cancelled_at is not None
            or alert.status != "DISPATCHED"
            or not accident.status.startswith(
                "ambulance_dispatched"
            )
        ):

            return fail(
                db,
                "INVALID_RESCUE_STATE",
                "Rescue state requires reconciliation",
            )

        if aid == original.ambulance_id:

            return fail(
                db,
                "SAME_AMBULANCE",
                "Select a different ambulance",
            )

        # Initial implementation supports only the
        # same hospital and existing destination.

        if original.receiving_hospital_id != hid:

            return fail(
                db,
                "TRANSFER_COORDINATION_REQUIRED",
                "Cross-hospital replacement is unavailable",
            )

        if not valid_location(
            original.victim_latitude,
            original.victim_longitude,
        ):

            return fail(
                db,
                "LOCATION_UNAVAILABLE",
                "Patient location unavailable",
            )

        reservation = lock(
            Reservation,
            dispatch_id=original.id,
        )

        if (
            reservation is None
            or reservation.accident_id != incident_id
            or reservation.ambulance_id != original.ambulance_id
            or reservation.driver_user_id != original.driver_user_id
        ):

            return fail(
                db,
                "RESERVATION_UNAVAILABLE",
                "Original rescue reservation unavailable",
            )

        candidate_assignment = db.query(
            Assignment
        ).filter_by(
            ambulance_id=aid,
            hospital_id=hid,
        ).first()

        if candidate_assignment is None:

            return fail(
                db,
                "NO_DRIVER",
                "Replacement driver unavailable",
            )

        uid = candidate_assignment.driver_user_id

        if body.expected_driver_user_id not in (None, uid):
            return fail(db, "ASSIGNMENT_CHANGED", "Refresh the selected ambulance and driver")
        if uid == original.driver_user_id:

            return fail(
                db,
                "SAME_DRIVER",
                "Select a different authorized driver",
            )

        drivers = {}

        memberships = {}

        for driver_id in sorted({
            uid,
            original.driver_user_id,
        }):

            drivers[driver_id] = lock_user(
                db,
                driver_id,
            )

            memberships[driver_id] = lock(
                Membership,
                hospital_id=hid,
                user_id=driver_id,
            )

        ambulances = {}

        assignments = {}

        for ambulance_id in sorted({
            aid,
            original.ambulance_id,
        }):

            ambulances[ambulance_id] = lock(
                Ambulance,
                id=ambulance_id,
                hospital_id=hid,
            )

            assignments[ambulance_id] = lock(
                Assignment,
                ambulance_id=ambulance_id,
                hospital_id=hid,
            )

        old_ambulance = ambulances[
            original.ambulance_id
        ]

        new_ambulance = ambulances[aid]

        old_assignment = assignments[
            original.ambulance_id
        ]

        new_assignment = assignments[aid]

        old_member = memberships[
            original.driver_user_id
        ]

        new_member = memberships[uid]

        new_driver = drivers[uid]

        if (
            old_ambulance is None
            or old_assignment is None
            or old_member is None
            or old_assignment.driver_user_id
                != original.driver_user_id
        ):

            return fail(
                db,
                "ORIGINAL_ASSIGNMENT_CHANGED",
                "Original ambulance assignment unavailable",
            )

        if (
            new_ambulance is None
            or not new_ambulance.is_active
            or new_ambulance.fleet_status != "OPERATIONAL"
            or new_assignment is None
            or new_assignment.driver_user_id != uid
            or new_driver is None
            or new_member is None
            or new_member.status != "ACCEPTED"
            or new_member.duty_status != "ON_DUTY"
        ):

            return fail(
                db,
                "REPLACEMENT_NOT_READY",
                "Replacement ambulance or driver unavailable",
            )

        if transfer_resource_is_busy(
            db,
            ambulance_id=aid,
            driver_user_id=uid,
        ):

            return fail(
                db,
                "TRANSFER_RESOURCE_BUSY",
                "Replacement ambulance or driver reserved for patient transfer",
            )

        if active_reservation(
            db,
            ambulance_id=aid,
            driver_user_id=uid,
        ):

            return fail(
                db,
                "RESOURCE_BUSY",
                "Replacement already reserved",
            )

        normalized = func.replace(
            func.replace(
                func.upper(
                    HospitalEmergencyAlert.ambulance_number
                ),
                " ",
                "",
            ),
            "-",
            "",
        )

        legacy_busy = db.query(
            HospitalEmergencyAlert.id
        ).filter(
            HospitalEmergencyAlert.status == "DISPATCHED",
            normalized == new_ambulance.registration_key,
        ).with_for_update().first()

        if legacy_busy:

            return fail(
                db,
                "AMBULANCE_BUSY",
                "Replacement has an existing emergency",
            )

        if not gps_ready(
            db,
            new_ambulance,
            new_driver,
        ):

            return fail(
                db,
                "GPS_NOT_READY",
                "Fresh replacement ambulance GPS required",
            )

        now = utc_now().replace(microsecond=0)

        replacement = Dispatch(
            accident_id=incident_id,
            alert_id=alert_id,
            hospital_id=hid,
            receiving_hospital_id=original.receiving_hospital_id,
            ambulance_id=aid,
            driver_user_id=uid,
            request_id=rid,
            status="ASSIGNED",
            revision=1,
            victim_latitude=original.victim_latitude,
            victim_longitude=original.victim_longitude,
            victim_location_at=original.victim_location_at,
            victim_accuracy_m=original.victim_accuracy_m,
            assigned_at=now,
            replaced_dispatch_id=original.id,
        )

        db.add(replacement)

        db.flush()

        original.status = "REPLACED"

        original.revision += 1

        original.updated_at = now

        old_ambulance.fleet_status = "OUT_OF_SERVICE"

        old_member.duty_status = "OFF_DUTY"

        db.add(History(
            dispatch_id=original.id,
            previous_status="ASSISTANCE_REQUIRED",
            new_status="REPLACED",
            actor_type="HOSPITAL",
            actor_hospital_id=hid,
            revision=original.revision,
            reason=json.dumps({
                "action": "REPLACE_BEFORE_PICKUP",
                "replacement_dispatch_id": replacement.id,
                "request_id": rid,
            }),
            created_at=now,
        ))

        db.add(History(
            dispatch_id=replacement.id,
            previous_status=None,
            new_status="ASSIGNED",
            actor_type="HOSPITAL",
            actor_hospital_id=hid,
            revision=1,
            reason=json.dumps({
                "action": "REPLACEMENT_ASSIGNED",
                "original_dispatch_id": original.id,
            }),
            created_at=now,
        ))

        # Delete and recreate the reservation inside
        # the SAME transaction. Never commit between them.

        db.delete(reservation)

        db.flush()

        db.add(Reservation(
            dispatch_id=replacement.id,
            accident_id=incident_id,
            ambulance_id=aid,
            driver_user_id=uid,
            reserved_at=now,
        ))

        alert.ambulance_number = (
            new_ambulance.registration_number
        )

        alert.driver_name = new_driver.full_name

        alert.driver_phone = new_driver.phone_number

        alert.eta_minutes = None

        db.flush()

        result = dispatch_data(replacement)

        result["replaced_dispatch_id"] = original.id

        db.commit()

        return success_response(
            result,
            "Replacement ambulance reserved",
            201,
        )

    except IntegrityError:

        db.rollback()

        result = replay()

        if result is not None:
            return result

        return fail(
            db,
            "REPLACEMENT_CONFLICT",
            "Replacement reservation conflict",
        )

    except OperationalError as exc:

        db.rollback()

        code = exc.orig.args[0] if exc.orig.args else None

        if code in (1205, 1213, 9007, 8028):

            return fail(
                db,
                "TRANSACTION_RETRY",
                "Retry using the same request identifier",
                503,
            )

        raise

    except Exception:

        db.rollback()

        raise


def replacement_matches(db, replacement, expected_revision):
    import json
    event = db.query(History).filter_by(
        dispatch_id=replacement.replaced_dispatch_id, revision=expected_revision + 1,
        actor_type="HOSPITAL", actor_hospital_id=replacement.hospital_id,
    ).with_for_update().first()
    try:
        detail = json.loads(event.reason)
        return (detail.get("action") == "REPLACE_BEFORE_PICKUP"
                and detail.get("replacement_dispatch_id") == replacement.id)
    except (TypeError, ValueError, AttributeError):
        return False


def assignment_matches(db, transfer, expected_revision):
    # The original revision advances on driver actions. Bind replays to the
    # immutable event that created the transfer, even after completion.
    import json
    event = db.query(History).filter_by(
        dispatch_id=transfer.original_dispatch_id, revision=expected_revision + 1,
        actor_type="HOSPITAL", actor_hospital_id=transfer.hospital_id,
    ).with_for_update().first()
    if event is None:
        return False
    try:
        detail = json.loads(event.reason)
        return (detail.get("action") == "ASSIGN_PATIENT_TRANSFER"
                and detail.get("transfer_id") == transfer.id)
    except (TypeError, ValueError, AttributeError):
        return False


def transfer_data(transfer):

    return {
        "id": transfer.id,
        "original_dispatch_id": (
            transfer.original_dispatch_id
        ),
        "hospital_id": transfer.hospital_id,
        "replacement_ambulance_id": (
            transfer.replacement_ambulance_id
        ),
        "replacement_driver_user_id": (
            transfer.replacement_driver_user_id
        ),
        "replacement_dispatch_id": (
            transfer.replacement_dispatch_id
        ),
        "request_id": transfer.request_id,
        "status": transfer.status,
        "revision": transfer.revision,
        "original_dispatch_revision": (
            transfer.original_dispatch_revision
        ),
        "transfer_latitude": (
            transfer.transfer_latitude
        ),
        "transfer_longitude": (
            transfer.transfer_longitude
        ),
        "transfer_accuracy_m": (
            transfer.transfer_accuracy_m
        ),
        "transfer_location_at": (
            transfer.transfer_location_at
        ),
        "location_source": transfer.location_source,
        "assigned_at": transfer.assigned_at,
        "accepted_at": transfer.accepted_at,
        "arrived_at": transfer.arrived_at,
        "patient_received_at": (
            transfer.patient_received_at
        ),
        "completed_at": transfer.completed_at,
        "cancelled_at": transfer.cancelled_at,
    }


@router.post(
    "/api/hospitals/dispatches/{dispatch_id}/assign-transfer",
    status_code=201,
)
def assign_patient_transfer(
    dispatch_id: int,
    body: ReplacementRequest,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    import os
    import json

    from sqlalchemy import func

    from app.models import (
        AmbulanceLatestLocation as Latest,
    )

    from app.models.ambulance_transfer import (
        AmbulancePatientTransfer as Transfer,
        AmbulanceTransferReservation as TransferReservation,
    )

    from app.services.ambulance_resource_guard import (
        lock_row,
        lock_resource_rows,
        resource_is_busy,
        active_transfer_for_dispatch,
        transfer_schema_enabled,
    )

    hid = hospital.id

    aid = body.ambulance_id

    rid = str(body.request_id)

    if (
        not transfer_schema_enabled()
        or os.getenv(
            "AMBULANCE_ENABLE_PATIENT_TRANSFER",
            "false",
        ).lower() != "true"
        or os.getenv(
            "AMBULANCE_ENABLE_REGISTERED_DISPATCH",
            "false",
        ).lower() != "true"
    ):

        return fail(
            db,
            "TRANSFER_DISABLED",
            "Patient transfer is unavailable",
            503,
        )

    if not hospital_approved(hid):

        return fail(
            db,
            "HOSPITAL_NOT_VERIFIED",
            "Hospital authorization unavailable",
            403,
        )

    def replay():

        existing = lock_row(
            db,
            Transfer,
            request_id=rid,
        )

        if existing is None:

            return None

        if (
            existing.hospital_id != hid
            or existing.original_dispatch_id != dispatch_id
            or existing.replacement_ambulance_id != aid
            or body.expected_driver_user_id not in (None, existing.replacement_driver_user_id)
            or not assignment_matches(db, existing, body.expected_revision)
        ):

            return fail(
                db,
                "REQUEST_CONFLICT",
                "Request identifier already used",
            )

        result = transfer_snapshot(existing)

        db.rollback()

        return success_response(
            result,
            "Transfer already recorded",
        )

    reference = db.query(Dispatch).filter_by(
        id=dispatch_id,
        hospital_id=hid,
    ).first()

    if reference is None:

        return fail(
            db,
            "NOT_FOUND",
            "Rescue unavailable",
            404,
        )

    incident_id = reference.accident_id

    alert_id = reference.alert_id

    try:

        accident = lock_row(
            db,
            Accident,
            id=incident_id,
        )

        alert = lock_row(
            db,
            HospitalEmergencyAlert,
            id=alert_id,
            hospital_id=hid,
            accident_id=incident_id,
        )

        owner = lock_hospital(
            db,
            hid,
        )

        original = lock_row(
            db,
            Dispatch,
            id=dispatch_id,
            hospital_id=hid,
            accident_id=incident_id,
            alert_id=alert_id,
        )

        if (
            accident is None
            or alert is None
            or owner is None
            or not owner.is_active
            or not hospital_approved(hid)
            or original is None
        ):

            return fail(
                db,
                "NOT_FOUND",
                "Rescue unavailable",
                404,
            )

        result = replay()

        if result is not None:

            return result

        if (
            original.status != "ASSISTANCE_REQUIRED"
            or original.revision != body.expected_revision
        ):

            return fail(
                db,
                "REVISION_OR_STATE_CONFLICT",
                "Refresh current rescue status",
            )

        if original.picked_up_at is None:

            return fail(
                db,
                "PATIENT_NOT_PICKED_UP",
                "Use before-pickup replacement",
            )

        if (
            original.accepted_at is None
            or original.victim_arrived_at is None
            or original.hospital_arrived_at is not None
            or original.handover_at is not None
            or original.completed_at is not None
            or original.cancelled_at is not None
            or alert.status != "DISPATCHED"
            or not accident.status.startswith(
                "ambulance_dispatched"
            )
        ):

            return fail(
                db,
                "INVALID_RESCUE_STATE",
                "Rescue state requires reconciliation",
            )

        if original.receiving_hospital_id != hid:

            return fail(
                db,
                "CROSS_HOSPITAL_TRANSFER_UNAVAILABLE",
                "Same-hospital transfer required",
            )

        reservation = lock_row(
            db,
            Reservation,
            dispatch_id=original.id,
        )

        if (
            reservation is None
            or reservation.accident_id != incident_id
            or reservation.ambulance_id
                != original.ambulance_id
            or reservation.driver_user_id
                != original.driver_user_id
        ):

            return fail(
                db,
                "RESERVATION_UNAVAILABLE",
                "Original rescue reservation unavailable",
            )

        if active_transfer_for_dispatch(
            db,
            original.id,
        ):

            return fail(
                db,
                "TRANSFER_ALREADY_ACTIVE",
                "A patient transfer is already assigned",
            )

        if aid == original.ambulance_id:

            return fail(
                db,
                "SAME_AMBULANCE",
                "Select another ambulance",
            )

        reference_assignment = db.query(
            Assignment
        ).filter_by(
            ambulance_id=aid,
            hospital_id=hid,
        ).first()

        if reference_assignment is None:

            return fail(
                db,
                "NO_DRIVER",
                "Replacement driver unavailable",
            )

        uid = reference_assignment.driver_user_id

        if body.expected_driver_user_id not in (None, uid):
            return fail(db, "ASSIGNMENT_CHANGED", "Refresh the selected ambulance and driver")
        if uid == original.driver_user_id:

            return fail(
                db,
                "SAME_DRIVER",
                "Select a different driver",
            )

        resources = lock_resource_rows(
            db,
            hospital_ids=[hid],
            ambulance_ids=[
                original.ambulance_id,
                aid,
            ],
            driver_user_ids=[
                original.driver_user_id,
                uid,
            ],
        )

        old_ambulance = resources["ambulances"][
            original.ambulance_id
        ]

        old_assignment = resources["assignments"][
            original.ambulance_id
        ]

        old_member = resources["memberships"][
            (hid, original.driver_user_id)
        ]

        old_driver = resources["drivers"][
            original.driver_user_id
        ]

        new_ambulance = resources["ambulances"][aid]

        new_assignment = resources["assignments"][aid]

        new_member = resources["memberships"][
            (hid, uid)
        ]

        new_driver = resources["drivers"][uid]

        if (
            old_ambulance is None
            or old_ambulance.hospital_id != hid
            or old_assignment is None
            or old_assignment.hospital_id != hid
            or old_assignment.driver_user_id
                != original.driver_user_id
            or old_member is None
            or old_member.status != "ACCEPTED"
            or old_member.duty_status != "ON_DUTY"
            or old_driver is None
            or not old_driver.is_active
        ):

            return fail(
                db,
                "ORIGINAL_ASSIGNMENT_CHANGED",
                "Original ambulance context unavailable",
            )

        if (
            new_ambulance is None
            or new_ambulance.hospital_id != hid
            or not new_ambulance.is_active
            or new_ambulance.fleet_status != "OPERATIONAL"
            or new_assignment is None
            or new_assignment.hospital_id != hid
            or new_assignment.driver_user_id != uid
            or new_driver is None
            or not new_driver.is_active
            or new_member is None
            or new_member.status != "ACCEPTED"
            or new_member.duty_status != "ON_DUTY"
        ):

            return fail(
                db,
                "REPLACEMENT_NOT_READY",
                "Replacement ambulance or driver unavailable",
            )

        if resource_is_busy(
            db,
            ambulance_id=aid,
            driver_user_id=uid,
        ):

            return fail(
                db,
                "RESOURCE_BUSY",
                "Replacement ambulance or driver reserved",
            )

        normalized = func.replace(
            func.replace(
                func.upper(
                    HospitalEmergencyAlert.ambulance_number
                ),
                " ",
                "",
            ),
            "-",
            "",
        )

        legacy_busy = db.query(
            HospitalEmergencyAlert.id
        ).filter(
            HospitalEmergencyAlert.status == "DISPATCHED",
            normalized == new_ambulance.registration_key,
        ).with_for_update().first()

        if legacy_busy:

            return fail(
                db,
                "AMBULANCE_BUSY",
                "Replacement has an existing emergency",
            )

        if not gps_ready(
            db,
            new_ambulance,
            new_driver,
        ):

            return fail(
                db,
                "GPS_NOT_READY",
                "Fresh replacement GPS required",
            )

        # Obtain the original ambulance's authenticated
        # GPS location. Never substitute accident GPS.

        latest = lock_row(
            db,
            Latest,
            ambulance_id=original.ambulance_id,
        )

        now = utc_now().replace(microsecond=0)

        if (
            latest is None
            or latest.dispatch_id != original.id
            or latest.driver_user_id
                != original.driver_user_id
            or latest.assignment_started_at
                != old_assignment.assigned_at
            or not latest.tracking_session_id
            or latest.is_mock
            or latest.captured_at is None
            or latest.received_at is None
            or latest.accuracy_m is None
            or not math.isfinite(latest.accuracy_m)
            or not 0 < latest.accuracy_m <= 30
            or not valid_location(
                latest.latitude,
                latest.longitude,
            )
        ):

            return fail(
                db,
                "TRANSFER_LOCATION_UNAVAILABLE",
                "Verify original ambulance location",
            )

        generation = max(
            old_assignment.assigned_at,
            old_member.updated_at,
            original.assigned_at,
        ).replace(microsecond=0)

        capture_age = (
            now - latest.captured_at
        ).total_seconds()

        receive_age = (
            now - latest.received_at
        ).total_seconds()

        if (
            latest.captured_at < generation
            or latest.received_at < generation
            or capture_age < -5
            or receive_age < 0
            or max(
                capture_age,
                receive_age,
            ) > 15
        ):

            return fail(
                db,
                "TRANSFER_LOCATION_STALE",
                "Fresh original ambulance GPS required",
            )

        # The original rescue remains active.
        # Increment its revision to invalidate
        # stale hospital mutation requests.

        original.revision += 1

        original.updated_at = now

        transfer = Transfer(
            original_dispatch_id=original.id,
            hospital_id=hid,
            replacement_ambulance_id=aid,
            replacement_driver_user_id=uid,
            request_id=rid,
            status="ASSIGNED",
            revision=1,
            original_dispatch_revision=original.revision,
            transfer_latitude=latest.latitude,
            transfer_longitude=latest.longitude,
            transfer_accuracy_m=latest.accuracy_m,
            transfer_location_at=latest.captured_at,
            location_source="ORIGINAL_AMBULANCE_GPS",
            assigned_at=now,
            updated_at=now,
        )

        db.add(transfer)

        db.flush()

        db.add(
            TransferReservation(
                transfer_id=transfer.id,
                original_dispatch_id=original.id,
                ambulance_id=aid,
                driver_user_id=uid,
                reserved_at=now,
            )
        )

        db.add(
            History(
                dispatch_id=original.id,
                previous_status="ASSISTANCE_REQUIRED",
                new_status="ASSISTANCE_REQUIRED",
                actor_type="HOSPITAL",
                actor_hospital_id=hid,
                revision=original.revision,
                reason=json.dumps({
                    "action": "ASSIGN_PATIENT_TRANSFER",
                    "transfer_id": transfer.id,
                    "replacement_ambulance_id": aid,
                    "replacement_driver_user_id": uid,
                    "original_reservation_retained": True,
                }),
                created_at=now,
            )
        )

        db.flush()

        result = transfer_snapshot(transfer)

        db.commit()

        return success_response(
            result,
            "Patient transfer ambulance reserved",
            201,
        )

    except IntegrityError:

        db.rollback()

        result = replay()

        if result is not None:

            return result

        return fail(
            db,
            "TRANSFER_CONFLICT",
            "Patient transfer reservation conflict",
        )

    except OperationalError as exc:

        db.rollback()

        code = exc.orig.args[0] if exc.orig.args else None

        if code in (1205, 1213, 9007, 8028):

            return fail(
                db,
                "TRANSACTION_RETRY",
                "Retry using the same request identifier",
                503,
            )

        raise

    except Exception:

        db.rollback()

        raise


from typing import Literal
from app.dependencies import get_current_user
from app.models import User, AmbulanceLatestLocation
from app.models.ambulance_transfer import (
    AmbulancePatientTransfer as PatientTransfer,
    AmbulanceTransferReservation as TransferHold,
)
from app.services.ambulance_resource_guard import (
    lock_row,
    lock_resource_rows,
    validate_transfer_reservation,
    transfer_schema_enabled,
)


class TransferActionRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(gt=0, strict=True)

    action: Literal[
        "ACCEPT_TRANSFER",
        "START_TRANSFER",
        "ARRIVE_AT_TRANSFER",
        "CONFIRM_PATIENT_RECEIVED",
    ]


class TransferConfirmationRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(gt=0, strict=True)

    request_id: UUID


class TransferCancellationRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(gt=0, strict=True)

    reason: str = Field(min_length=1, max_length=500)


class TransferFailure(Exception):

    def __init__(self, code, message, status=409):

        self.code = code
        self.message = message
        self.status = status


def transfer_require(condition, code, message, status=409):

    if not condition:

        raise TransferFailure(
            code,
            message,
            status,
        )


def transfer_distance(lat1, lon1, lat2, lon2):

    p1 = math.radians(lat1)
    p2 = math.radians(lat2)

    dp = p2 - p1
    dl = math.radians(lon2 - lon1)

    a = (
        math.sin(dp / 2) ** 2
        + math.cos(p1)
        * math.cos(p2)
        * math.sin(dl / 2) ** 2
    )

    return 6371000 * 2 * math.asin(
        math.sqrt(max(0, min(1, a)))
    )


def transfer_context(
    db,
    transfer_id,
    *,
    hospital_id=None,
    driver_id=None,
):

    transfer_require(
        transfer_schema_enabled(),
        "TRANSFER_UNAVAILABLE",
        "Patient transfer unavailable",
        503,
    )

    reference = db.query(
        PatientTransfer
    ).filter_by(
        id=transfer_id
    ).first()

    transfer_require(
        reference is not None,
        "NOT_FOUND",
        "Transfer unavailable",
        404,
    )

    hid = reference.hospital_id

    transfer_require(
        hospital_id is None or hospital_id == hid,
        "NOT_FOUND",
        "Transfer unavailable",
        404,
    )

    transfer_require(
        driver_id is None
        or driver_id == reference.replacement_driver_user_id,
        "NOT_FOUND",
        "Transfer unavailable",
        404,
    )

    original_reference = db.get(
        Dispatch,
        reference.original_dispatch_id,
    )

    transfer_require(
        original_reference is not None,
        "NOT_FOUND",
        "Transfer unavailable",
        404,
    )

    accident = lock_row(
        db,
        Accident,
        id=original_reference.accident_id,
    )

    alert = lock_row(
        db,
        HospitalEmergencyAlert,
        id=original_reference.alert_id,
    )

    hospital = lock_hospital(db, hid)

    original = lock_row(
        db,
        Dispatch,
        id=reference.original_dispatch_id,
    )

    transfer = lock_row(
        db,
        PatientTransfer,
        id=transfer_id,
    )

    transfer_require(
        hospital is not None
        and hospital.is_active
        and hospital_approved(hid)
        and original is not None
        and transfer is not None
        and original.hospital_id == hid
        and original.receiving_hospital_id == hid
        and accident is not None
        and alert is not None
        and alert.hospital_id == hid
        and alert.accident_id == accident.id
        and original.alert_id == alert.id and original.accident_id == accident.id
        and transfer.original_dispatch_id == original.id and transfer.hospital_id == hid
        and (driver_id is None or transfer.replacement_driver_user_id == driver_id),
        "NOT_FOUND",
        "Transfer unavailable",
        404,
    )

    if transfer.status in ("COMPLETED", "CANCELLED"):

        return {
            "transfer": transfer,
            "original": original,
            "accident": accident,
            "alert": alert,
        }

    transfer_require(
        original.status == "ASSISTANCE_REQUIRED"
        and original.picked_up_at is not None
        and original.revision
            == transfer.original_dispatch_revision
        and alert.status == "DISPATCHED"
        and accident.status.startswith("ambulance_dispatched")
        and original.cancelled_at is None and original.completed_at is None
        and original.handover_at is None and original.hospital_arrived_at is None,
        "ORIGINAL_STATE_CHANGED",
        "Original rescue requires reconciliation",
    )

    original_hold = lock_row(
        db,
        Reservation,
        dispatch_id=original.id,
    )

    transfer_require(
        original_hold is not None
        and original_hold.accident_id == original.accident_id
        and original_hold.ambulance_id == original.ambulance_id
        and original_hold.driver_user_id == original.driver_user_id,
        "RESERVATION_UNAVAILABLE",
        "Original reservation unavailable",
    )

    resources = lock_resource_rows(
        db,
        hospital_ids=[hid],
        ambulance_ids=[
            original.ambulance_id,
            transfer.replacement_ambulance_id,
        ],
        driver_user_ids=[
            original.driver_user_id,
            transfer.replacement_driver_user_id,
        ],
    )

    hold = lock_row(
        db,
        TransferHold,
        transfer_id=transfer.id,
    )

    transfer_require(
        validate_transfer_reservation(transfer, hold),
        "TRANSFER_RESERVATION_UNAVAILABLE",
        "Transfer reservation unavailable",
    )

    aid = transfer.replacement_ambulance_id
    uid = transfer.replacement_driver_user_id

    ambulance = resources["ambulances"][aid]
    driver = resources["drivers"][uid]
    assignment = resources["assignments"][aid]
    member = resources["memberships"][(hid, uid)]

    transfer_require(
        ambulance is not None
        and ambulance.hospital_id == hid
        and ambulance.is_active
        and ambulance.fleet_status == "OPERATIONAL"
        and driver is not None
        and driver.is_active
        and assignment is not None
        and assignment.hospital_id == hid
        and assignment.driver_user_id == uid
        and member is not None
        and member.status == "ACCEPTED"
        and member.duty_status == "ON_DUTY",
        "REPLACEMENT_CONTEXT_CHANGED",
        "Replacement assignment unavailable",
    )

    conflicting = db.query(
        Reservation
    ).filter(
        (Reservation.ambulance_id == aid)
        | (Reservation.driver_user_id == uid)
    ).with_for_update().first()

    transfer_require(
        conflicting is None,
        "RESOURCE_CONFLICT",
        "Replacement has a conflicting reservation",
    )

    return {
        "transfer": transfer,
        "original": original,
        "accident": accident,
        "alert": alert,
        "hold": hold,
        "original_hold": original_hold,
        "resources": resources,
        "ambulance": ambulance,
        "driver": driver,
        "assignment": assignment,
        "member": member,
    }


def transfer_gps(db, context):

    transfer = context["transfer"]

    latest = lock_row(
        db,
        AmbulanceLatestLocation,
        ambulance_id=transfer.replacement_ambulance_id,
    )

    now = utc_now()

    transfer_require(
        latest is not None
        and latest.driver_user_id
            == transfer.replacement_driver_user_id
        and latest.dispatch_id is None
        and latest.assignment_started_at
            == context["assignment"].assigned_at
        and not latest.is_mock
        and bool(latest.tracking_session_id)
        and latest.sequence_number > 0
        and latest.captured_at is not None
        and latest.received_at is not None
        and latest.accuracy_m is not None
        and math.isfinite(latest.accuracy_m)
        and 0 < latest.accuracy_m <= 30
        and valid_location(
            latest.latitude,
            latest.longitude,
        ),
        "GPS_NOT_READY",
        "Fresh accurate replacement GPS required",
    )

    generation = max(
        context["assignment"].assigned_at,
        context["member"].updated_at,
        transfer.assigned_at,
    ).replace(microsecond=0)

    age = (now - latest.captured_at).total_seconds()
    received_age = (
        now - latest.received_at
    ).total_seconds()

    transfer_require(
        latest.captured_at >= generation
        and latest.received_at >= generation
        and -5 <= age <= 15
        and 0 <= received_age <= 15,
        "GPS_STALE",
        "Replacement GPS is stale",
    )

    return latest


def verify_transfer_arrival(db, context):

    transfer = context["transfer"]

    latest = transfer_gps(db, context)

    original = context["original"]

    old_latest = lock_row(
        db,
        AmbulanceLatestLocation,
        ambulance_id=original.ambulance_id,
    )

    resources = context["resources"]

    old_assignment = resources["assignments"][
        original.ambulance_id
    ]

    old_member = resources["memberships"][
        (original.hospital_id, original.driver_user_id)
    ]

    now = utc_now()

    transfer_require(
        old_assignment is not None
        and old_member is not None
        and old_member.status == "ACCEPTED"
        and old_member.duty_status == "ON_DUTY"
        and old_assignment.driver_user_id
            == original.driver_user_id
        and old_latest is not None
        and old_latest.dispatch_id == original.id
        and old_latest.driver_user_id
            == original.driver_user_id
        and old_latest.assignment_started_at
            == old_assignment.assigned_at
        and not old_latest.is_mock
        and bool(old_latest.tracking_session_id)
        and old_latest.sequence_number > 0
        and old_latest.captured_at is not None
        and old_latest.received_at is not None
        and old_latest.accuracy_m is not None
        and math.isfinite(old_latest.accuracy_m)
        and 0 < old_latest.accuracy_m <= 30
        and valid_location(
            old_latest.latitude,
            old_latest.longitude,
        ),
        "ORIGINAL_GPS_UNAVAILABLE",
        "Original ambulance GPS unavailable",
    )

    generation = max(old_assignment.assigned_at, old_member.updated_at,
                     original.assigned_at, transfer.assigned_at).replace(microsecond=0)
    transfer_require(
        old_latest.captured_at >= generation and old_latest.received_at >= generation
        and -5 <= (now - old_latest.captured_at).total_seconds() <= 15
        and 0 <= (
            now - old_latest.received_at
        ).total_seconds() <= 15,
        "ORIGINAL_GPS_STALE",
        "Original ambulance GPS is stale",
    )

    distance = transfer_distance(
        latest.latitude,
        latest.longitude,
        old_latest.latitude,
        old_latest.longitude,
    )

    transfer_require(
        distance
        + latest.accuracy_m
        + old_latest.accuracy_m <= 100,
        "TRANSFER_ARRIVAL_NOT_VERIFIED",
        "Both ambulances must be near each other",
    )

    destination_distance = transfer_distance(
        latest.latitude,
        latest.longitude,
        transfer.transfer_latitude,
        transfer.transfer_longitude,
    )

    transfer_require(
        destination_distance + latest.accuracy_m <= 100,
        "TRANSFER_LOCATION_CHANGED",
        "Transfer destination requires verification",
    )

    return latest


def transfer_snapshot(transfer):

    result = transfer_data(transfer)

    actions = {
        "ASSIGNED": ["ACCEPT_TRANSFER"],
        "ACCEPTED": ["START_TRANSFER"],
        "EN_ROUTE": ["ARRIVE_AT_TRANSFER"],
        "ARRIVED": ["CONFIRM_PATIENT_RECEIVED"],
    }

    result["available_actions"] = actions.get(
        transfer.status,
        [],
    )

    result["route_status"] = "NAVIGATION_NOT_REQUIRED"
    result["route_available"] = False
    result["route"] = None
    result["eta_seconds"] = None

    return result


def transfer_error(db, exc):

    db.rollback()

    if isinstance(exc, TransferFailure):

        return error_response(
            exc.code,
            exc.message,
            exc.status,
        )

    if isinstance(exc, IntegrityError):

        return error_response(
            "TRANSFER_CONFLICT",
            "Transfer transaction conflict",
            409,
        )

    if isinstance(exc, OperationalError):

        code = exc.orig.args[0] if exc.orig.args else None

        if code in (1205, 1213, 9007, 8028):

            return error_response(
                "TRANSACTION_RETRY",
                "Refresh and retry the request",
                503,
            )

    raise exc


@router.get(
    "/api/users/driver/transfers/active"
)
def get_active_patient_transfer(
    navigation: bool = False,
    credentials=Depends(user_bearer),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    if not transfer_schema_enabled():

        return success_response(None)

    try:

        hold = db.query(TransferHold).filter_by(
            driver_user_id=user.id,
        ).first()

        if hold is None:

            return success_response(None)

        context = transfer_context(
            db,
            hold.transfer_id,
            driver_id=user.id,
        )

        transfer = context["transfer"]
        if transfer.status in ("CANCELLED", "COMPLETED"):
            return success_response(None)
        result = transfer_snapshot(transfer)
        if navigation and transfer.status == "EN_ROUTE":
            from app.services.ambulance_transfer_routing import transfer_route
            from app.routers.ambulance_tracking import public_location
            from app.services.ambulance_route_tracking import unavailable
            uid, tid = user.id, transfer.id

            def revalidate():
                nonlocal context
                account = get_current_user(credentials=credentials, db=db)
                transfer_require(account.id == uid, "NOT_FOUND", "Transfer unavailable", 404)
                context = transfer_context(db, tid, driver_id=uid)
                current = context["transfer"]
                transfer_require(current.status == "EN_ROUTE", "TRANSFER_CHANGED", "Refresh transfer")
                return current, transfer_gps(db, context)

            try:
                route = transfer_route(db, transfer, transfer_gps(db, context), revalidate)
                result.update(route)
                result["location"] = public_location(transfer_gps(db, context), True)
                result["connectivity"] = result["location"]["connectivity"]
            except TransferFailure as exc:
                if exc.code not in ("GPS_STALE", "GPS_NOT_READY"):
                    raise
                result.update(unavailable(exc.code, "TO_TRANSFER"))
            db.commit()
        return success_response(result)

    except Exception as exc:

        return transfer_error(db, exc)


@router.get(
    "/api/hospitals/dispatches/{dispatch_id}/transfer"
)
def get_hospital_patient_transfer(
    dispatch_id: int,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    if not transfer_schema_enabled():

        return success_response(None)

    if not hospital_approved(hospital.id):

        return fail(
            db,
            "NOT_FOUND",
            "Transfer unavailable",
            404,
        )

    original = db.query(Dispatch).filter_by(
        id=dispatch_id,
        hospital_id=hospital.id,
    ).first()

    if original is None:

        return fail(
            db,
            "NOT_FOUND",
            "Transfer unavailable",
            404,
        )

    hold = db.query(TransferHold).filter_by(
        original_dispatch_id=dispatch_id,
    ).first()

    if hold is None:

        return success_response(None)

    try:

        context = transfer_context(
            db,
            hold.transfer_id,
            hospital_id=hospital.id,
        )

        return success_response(
            transfer_snapshot(context["transfer"])
        )

    except Exception as exc:

        return transfer_error(db, exc)


@router.post(
    "/api/users/driver/transfers/{transfer_id}/actions"
)
def perform_transfer_action(
    transfer_id: int,
    body: TransferActionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    import json

    transitions = {
        "ACCEPT_TRANSFER": (
            "ASSIGNED",
            "ACCEPTED",
            "accepted_at",
        ),
        "START_TRANSFER": (
            "ACCEPTED",
            "EN_ROUTE",
            "departed_at",
        ),
        "ARRIVE_AT_TRANSFER": (
            "EN_ROUTE",
            "ARRIVED",
            "arrived_at",
        ),
        "CONFIRM_PATIENT_RECEIVED": (
            "ARRIVED",
            "PATIENT_RECEIVED",
            "patient_received_at",
        ),
    }

    try:

        context = transfer_context(
            db,
            transfer_id,
            driver_id=user.id,
        )

        transfer = context["transfer"]

        old, new, timestamp_field = transitions[
            body.action
        ]

        if (
            transfer.status == new
            and transfer.revision
                == body.expected_revision + 1
        ):

            return success_response(
                transfer_snapshot(transfer),
                "Action already recorded",
            )

        transfer_require(
            transfer.status == old
            and transfer.revision == body.expected_revision,
            "REVISION_OR_STATE_CONFLICT",
            "Refresh transfer before continuing",
        )

        if body.action in (
            "ARRIVE_AT_TRANSFER",
            "CONFIRM_PATIENT_RECEIVED",
        ):

            verify_transfer_arrival(db, context)

        else:

            transfer_gps(db, context)

        now = utc_now().replace(microsecond=0)

        transfer.status = new
        transfer.revision += 1
        transfer.updated_at = now

        setattr(
            transfer,
            timestamp_field,
            now,
        )

        original = context["original"]

        original.revision += 1
        original.updated_at = now

        transfer.original_dispatch_revision = (
            original.revision
        )

        db.add(History(
            dispatch_id=original.id,
            previous_status="ASSISTANCE_REQUIRED",
            new_status="ASSISTANCE_REQUIRED",
            actor_type="DRIVER",
            actor_user_id=user.id,
            revision=original.revision,
            reason=json.dumps({
                "action": body.action,
                "transfer_id": transfer.id,
                "transfer_status": new,
            }),
            created_at=now,
        ))

        db.flush()

        result = transfer_snapshot(transfer)

        db.commit()

        return success_response(result)

    except Exception as exc:

        return transfer_error(db, exc)


@router.post(
    "/api/hospitals/transfers/{transfer_id}/cancel"
)
def cancel_patient_transfer(
    transfer_id: int,
    body: TransferCancellationRequest,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    import json

    try:

        context = transfer_context(
            db,
            transfer_id,
            hospital_id=hospital.id,
        )

        transfer = context["transfer"]

        if (transfer.status == "CANCELLED" and transfer.revision == body.expected_revision + 1
                and transfer.cancellation_reason == body.reason.strip()):
            return success_response(transfer_snapshot(transfer), "Transfer already cancelled")
        transfer_require(
            transfer.status in (
                "ASSIGNED",
                "ACCEPTED",
                "EN_ROUTE",
                "ARRIVED",
            )
            and transfer.patient_received_at is None
            and transfer.revision == body.expected_revision,
            "TRANSFER_CANNOT_CANCEL",
            "Patient custody must be resolved",
        )

        reason = body.reason.strip()

        transfer_require(
            bool(reason),
            "REASON_REQUIRED",
            "Cancellation reason required",
            422,
        )

        now = utc_now().replace(microsecond=0)

        transfer.status = "CANCELLED"
        transfer.revision += 1
        transfer.cancelled_at = now
        transfer.cancellation_reason = reason
        transfer.updated_at = now

        original = context["original"]

        original.revision += 1
        original.updated_at = now

        transfer.original_dispatch_revision = (
            original.revision
        )

        db.delete(context["hold"])

        db.add(History(
            dispatch_id=original.id,
            previous_status="ASSISTANCE_REQUIRED",
            new_status="ASSISTANCE_REQUIRED",
            actor_type="HOSPITAL",
            actor_hospital_id=hospital.id,
            revision=original.revision,
            reason=json.dumps({
                "action": "CANCEL_PATIENT_TRANSFER",
                "transfer_id": transfer.id,
                "reason": reason,
            }),
            created_at=now,
        ))

        db.flush()

        result = transfer_snapshot(transfer)

        db.commit()

        return success_response(result)

    except Exception as exc:

        return transfer_error(db, exc)


@router.post(
    "/api/hospitals/transfers/{transfer_id}/confirm"
)
def confirm_patient_transfer(
    transfer_id: int,
    body: TransferConfirmationRequest,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    import json

    try:

        context = transfer_context(
            db,
            transfer_id,
            hospital_id=hospital.id,
        )

        transfer = context["transfer"]

        original = context["original"]

        request_id = str(body.request_id)

        if transfer.status == "COMPLETED":

            existing = db.get(
                Dispatch,
                transfer.replacement_dispatch_id,
            )

            transfer_require(
                existing is not None
                and existing.request_id == request_id
                and transfer.revision
                    == body.expected_revision + 1,
                "REQUEST_CONFLICT",
                "Transfer already confirmed",
            )

            return success_response(
                transfer_snapshot(transfer),
                "Transfer already confirmed",
            )

        transfer_require(
            transfer.status == "PATIENT_RECEIVED"
            and transfer.patient_received_at is not None
            and transfer.revision == body.expected_revision,
            "PATIENT_RECEIPT_REQUIRED",
            "Driver must confirm physical patient receipt",
        )

        verify_transfer_arrival(db, context)

        resources = context["resources"]

        old_ambulance = resources["ambulances"][
            original.ambulance_id
        ]

        old_member = resources["memberships"][
            (original.hospital_id, original.driver_user_id)
        ]

        transfer_require(
            old_ambulance is not None
            and old_member is not None,
            "ORIGINAL_CONTEXT_UNAVAILABLE",
            "Original ambulance context unavailable",
        )

        now = utc_now().replace(microsecond=0)

        replacement = Dispatch(
            accident_id=original.accident_id,
            alert_id=original.alert_id,
            hospital_id=original.hospital_id,
            receiving_hospital_id=original.receiving_hospital_id,
            ambulance_id=transfer.replacement_ambulance_id,
            driver_user_id=transfer.replacement_driver_user_id,
            request_id=request_id,
            status="PATIENT_PICKED_UP",
            revision=1,
            victim_latitude=original.victim_latitude,
            victim_longitude=original.victim_longitude,
            victim_location_at=original.victim_location_at,
            victim_accuracy_m=original.victim_accuracy_m,
            assigned_at=transfer.assigned_at,
            accepted_at=transfer.accepted_at,
            victim_arrived_at=transfer.arrived_at,
            picked_up_at=transfer.patient_received_at,
            replaced_dispatch_id=original.id,
        )

        db.add(replacement)
        db.flush()

        original.status = "REPLACED"
        original.revision += 1
        original.updated_at = now

        old_ambulance.fleet_status = "OUT_OF_SERVICE"
        old_member.duty_status = "OFF_DUTY"

        transfer.status = "COMPLETED"
        transfer.revision += 1
        transfer.replacement_dispatch_id = replacement.id
        transfer.confirmed_by_hospital_at = now
        transfer.completed_at = now
        transfer.updated_at = now

        db.delete(context["original_hold"])
        db.delete(context["hold"])

        db.flush()

        db.add(Reservation(
            dispatch_id=replacement.id,
            accident_id=original.accident_id,
            ambulance_id=replacement.ambulance_id,
            driver_user_id=replacement.driver_user_id,
            reserved_at=now,
        ))

        alert = context["alert"]

        alert.ambulance_number = (
            context["ambulance"].registration_number
        )

        alert.driver_name = context["driver"].full_name
        alert.driver_phone = context["driver"].phone_number
        alert.eta_minutes = None

        db.add(History(
            dispatch_id=original.id,
            previous_status="ASSISTANCE_REQUIRED",
            new_status="REPLACED",
            actor_type="HOSPITAL",
            actor_hospital_id=hospital.id,
            revision=original.revision,
            reason=json.dumps({
                "action": "CONFIRM_PATIENT_TRANSFER",
                "transfer_id": transfer.id,
                "replacement_dispatch_id": replacement.id,
            }),
            created_at=now,
        ))

        db.add(History(
            dispatch_id=replacement.id,
            previous_status=None,
            new_status="PATIENT_PICKED_UP",
            actor_type="HOSPITAL",
            actor_hospital_id=hospital.id,
            revision=1,
            reason=json.dumps({
                "action": "PATIENT_TRANSFER_COMPLETED",
                "original_dispatch_id": original.id,
                "transfer_id": transfer.id,
            }),
            created_at=now,
        ))

        db.flush()

        result = transfer_snapshot(transfer)

        db.commit()

        return success_response(
            result,
            "Patient transfer confirmed",
        )

    except Exception as exc:

        return transfer_error(db, exc)
