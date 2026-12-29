
from app.services.ambulance_resource_guard import transfer_resource_is_busy

from app.services.ambulance_reservations import active_reservation
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.database import get_db
from app.dependencies import get_current_user, get_current_hospital

from app.models import (
    User,
    Hospital,
    Ambulance,
    HospitalDriverMembership as Membership,
    AmbulanceDriverAssignment as Assignment,
)

from app.routers.ambulance_drivers import (
    hospital_approved,
    lock_hospital,
    lock_user,
)

from app.routers.ambulances import legacy_busy
from app.utils.response import success_response, error_response

router = APIRouter(tags=["Ambulance Duty"])


class AssignDriver(BaseModel):
    model_config = ConfigDict(extra="forbid")
    membership_id: int = Field(gt=0)


def failure(db, code, message, status=409):
    db.rollback()
    return error_response(code, message, status)


def lock_ambulance(db, hospital_id, ambulance_id):
    return db.query(Ambulance).filter_by(
        id=ambulance_id,
        hospital_id=hospital_id,
    ).populate_existing().with_for_update().first()


def lock_membership(db, hospital_id, user_id):
    return db.query(Membership).filter_by(
        hospital_id=hospital_id,
        user_id=user_id,
    ).populate_existing().with_for_update().first()


def duty_data(member, ambulance, assignment):
    return {
        "membership_id": member.id,
        "hospital_id": member.hospital_id,
        "driver_user_id": member.user_id,
        "ambulance_id": ambulance.id,
        "registration_number": ambulance.registration_number,
        "ambulance_type": ambulance.ambulance_type,
        "fleet_status": ambulance.fleet_status,
        "duty_status": member.duty_status,
        "assigned_at": assignment.assigned_at,
        "connectivity_status": "UNAVAILABLE",
        "dispatch_ready": False,
    }


@router.post("/api/hospitals/ambulances/{ambulance_id}/assign-driver")
def assign_driver(
    ambulance_id: int,
    body: AssignDriver,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):
    hid = hospital.id

    if not lock_hospital(db, hid) or not hospital_approved(hid):
        return failure(
            db, "HOSPITAL_NOT_VERIFIED",
            "Hospital authorization unavailable", 403
        )

    reference = db.query(Membership).filter_by(
        id=body.membership_id,
        hospital_id=hid,
    ).first()

    if not reference:
        return failure(
            db, "NOT_FOUND", "Driver membership not found", 404
        )

    uid = reference.user_id

    if not lock_user(db, uid):
        return failure(
            db, "DRIVER_INACTIVE", "Driver unavailable"
        )

    member = lock_membership(db, hid, uid)

    if not member or member.status != "ACCEPTED":
        return failure(
            db, "DRIVER_NOT_AUTHORIZED",
            "Driver must accept the invitation first", 403
        )

    ambulance = lock_ambulance(db, hid, ambulance_id)

    if not ambulance:
        return failure(
            db, "NOT_FOUND", "Ambulance not found", 404
        )

    if not ambulance.is_active or ambulance.fleet_status != "OPERATIONAL":
        return failure(
            db, "AMBULANCE_UNAVAILABLE",
            "Ambulance is not operational"
        )

    if (
        (active_reservation(db, ambulance_id=ambulance.id) or transfer_resource_is_busy(db, ambulance_id=ambulance.id))
        or legacy_busy(db, ambulance)
    ):
        return failure(
            db, "AMBULANCE_BUSY", "Ambulance is dispatched"
        )

    existing = db.query(Assignment).filter_by(
        ambulance_id=ambulance_id
    ).with_for_update().first()

    if existing:
        if existing.driver_user_id == uid:
            result = duty_data(member, ambulance, existing)
            db.rollback()
            return success_response(result, "Already assigned")

        return failure(
            db, "AMBULANCE_ASSIGNED",
            "Ambulance already has a driver"
        )

    if member.duty_status != "OFF_DUTY":
        return failure(
            db, "DRIVER_ON_DUTY", "Driver must be off duty"
        )

    if db.query(Assignment).filter_by(
        driver_user_id=uid
    ).with_for_update().first():
        return failure(
            db, "DRIVER_ASSIGNED",
            "Driver already has an ambulance"
        )

    assignment = Assignment(
        ambulance_id=ambulance_id,
        hospital_id=hid,
        driver_user_id=uid,
    )

    try:
        db.add(assignment)
        db.flush()

        result = duty_data(member, ambulance, assignment)

        db.commit()

        return success_response(
            result, "Driver assigned", 201
        )

    except IntegrityError:
        return failure(
            db, "ASSIGNMENT_CONFLICT",
            "Conflicting driver or ambulance assignment"
        )


@router.delete("/api/hospitals/ambulances/{ambulance_id}/assign-driver")
def unassign_driver(
    ambulance_id: int,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):
    hid = hospital.id

    if not lock_hospital(db, hid):
        return failure(
            db, "HOSPITAL_INACTIVE",
            "Hospital unavailable", 403
        )

    ambulance = lock_ambulance(db, hid, ambulance_id)

    if not ambulance:
        return failure(
            db, "NOT_FOUND", "Ambulance not found", 404
        )

    assignment = db.query(Assignment).filter_by(
        ambulance_id=ambulance_id,
        hospital_id=hid,
    ).with_for_update().first()

    if not assignment:
        db.rollback()
        return success_response(
            {"assigned": False}, "Already unassigned"
        )

    member = lock_membership(
        db, hid, assignment.driver_user_id
    )

    if not member or member.duty_status != "OFF_DUTY":
        return failure(
            db, "DRIVER_ON_DUTY",
            "Driver must stop duty before unassignment"
        )

    if (
        (active_reservation(db, ambulance_id=ambulance.id) or transfer_resource_is_busy(db, ambulance_id=ambulance.id))
        or legacy_busy(db, ambulance)
    ):
        return failure(
            db, "AMBULANCE_BUSY",
            "Ambulance has an active emergency"
        )

    db.delete(assignment)
    db.commit()

    return success_response(
        {"assigned": False}, "Driver unassigned"
    )


@router.get("/api/users/driver/duty")
def current_duty(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(
        Assignment, Ambulance, Membership, Hospital
    ).join(
        Ambulance, Ambulance.id == Assignment.ambulance_id
    ).join(
        Membership,
        (Membership.hospital_id == Assignment.hospital_id)
        & (Membership.user_id == Assignment.driver_user_id)
    ).join(
        Hospital, Hospital.id == Assignment.hospital_id
    ).filter(
        Assignment.driver_user_id == user.id
    ).first()

    if not row:
        return success_response({
            "assigned": False,
            "duty_status": "OFF_DUTY",
            "dispatch_ready": False,
        })

    assignment, ambulance, member, hospital = row
    from app.services.ambulance_readiness import ready_fleet
    ready = ambulance.id in ready_fleet(db, hospital, ambulance.id)
    return success_response({
        **duty_data(member, ambulance, assignment),
        "assigned": True,
        "dispatch_ready": ready,
        "driver_authorized": (
            member.status == "ACCEPTED"
            and bool(hospital.is_active)
            and hospital_approved(hospital.id)
        ),
        "hospital_name": hospital.name,
    })


def change_duty(db, user, start):

    reference = db.query(Assignment).filter_by(
        driver_user_id=user.id
    ).first()

    if not reference:
        return failure(
            db, "NO_ASSIGNMENT",
            "No ambulance assigned"
        )

    hid = reference.hospital_id
    aid = reference.ambulance_id

    hospital = db.query(Hospital).filter_by(
        id=hid
    ).populate_existing().with_for_update().first()

    if not hospital:
        return failure(
            db, "HOSPITAL_UNAVAILABLE",
            "Hospital unavailable"
        )

    if not lock_user(db, user.id):
        return failure(
            db, "DRIVER_INACTIVE", "Driver unavailable", 403
        )

    member = lock_membership(db, hid, user.id)
    ambulance = lock_ambulance(db, hid, aid)

    assignment = db.query(Assignment).filter_by(
        ambulance_id=aid,
        hospital_id=hid,
        driver_user_id=user.id,
    ).populate_existing().with_for_update().first()

    if not member or not ambulance or not assignment:
        return failure(
            db, "ASSIGNMENT_CHANGED",
            "Ambulance assignment has changed"
        )

    if start:

        if (
            member.status != "ACCEPTED"
            or not hospital.is_active
            or not hospital_approved(hid)
        ):
            return failure(
                db, "NOT_AUTHORIZED",
                "Driver authorization unavailable", 403
            )

        if (
            not ambulance.is_active
            or ambulance.fleet_status != "OPERATIONAL"
        ):
            return failure(
                db, "AMBULANCE_UNAVAILABLE",
                "Ambulance not operational"
            )

        if legacy_busy(db, ambulance):
            return failure(
                db, "AMBULANCE_BUSY",
                "Ambulance already dispatched"
            )

        member.duty_status = "ON_DUTY"

    else:

        if (
            (active_reservation(
                db,
                ambulance_id=ambulance.id,
                driver_user_id=user.id,
            ) or transfer_resource_is_busy(
                db,
                ambulance_id=ambulance.id,
                driver_user_id=user.id,
            ))
            or legacy_busy(db, ambulance)
        ):
            return failure(
                db, "ACTIVE_EMERGENCY",
                "Cannot stop duty during an emergency"
            )

        member.duty_status = "OFF_DUTY"

    db.flush()

    result = duty_data(member, ambulance, assignment)

    db.commit()

    return success_response(
        result,
        "Duty started" if start else "Duty stopped"
    )


@router.post("/api/users/driver/duty/start")
def start_duty(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return change_duty(db, user, True)


@router.post("/api/users/driver/duty/stop")
def stop_duty(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return change_duty(db, user, False)
