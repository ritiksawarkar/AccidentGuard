
from app.services.ambulance_resource_guard import transfer_resource_is_busy

from app.services.ambulance_reservations import active_reservation
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func

from app.database import get_db
from app.dependencies import get_current_hospital

from app.models import (
    Hospital,
    HospitalEmergencyAlert,
    Ambulance,
    AmbulanceDriverAssignment,
)

from app.utils.response import success_response, error_response

router = APIRouter(
    prefix="/api/hospitals/ambulances",
    tags=["Ambulance Fleet"],
)


class AmbulanceCreate(BaseModel):

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    registration_number: str = Field(
        min_length=3,
        max_length=50,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9 -]*$",
    )

    display_name: str | None = Field(
        default=None,
        max_length=100,
    )

    ambulance_type: Literal[
        "BLS", "ALS", "PATIENT_TRANSPORT", "OTHER"
    ]


class AmbulanceUpdate(BaseModel):

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    display_name: str | None = Field(
        default=None,
        max_length=100,
    )

    ambulance_type: Literal[
        "BLS", "ALS", "PATIENT_TRANSPORT", "OTHER"
    ] | None = None

    fleet_status: Literal[
        "OPERATIONAL",
        "MAINTENANCE",
        "OUT_OF_SERVICE",
    ] | None = None


def registration_key(value: str) -> str:
    return value.upper().replace(" ", "").replace("-", "")


def serialize(ambulance, assignment=None):

    return {
        "id": ambulance.id,
        "hospital_id": ambulance.hospital_id,
        "registration_number": ambulance.registration_number,
        "display_name": ambulance.display_name,
        "ambulance_type": ambulance.ambulance_type,
        "fleet_status": ambulance.fleet_status,
        "is_active": ambulance.is_active,

        "driver_user_id": (
            assignment.driver_user_id
            if assignment else None
        ),

        "driver_assigned": assignment is not None,
        "connectivity_status": "UNAVAILABLE",
        "dispatch_ready": False,

        "created_at": ambulance.created_at,
        "updated_at": ambulance.updated_at,
    }


def owned(db, hospital_id, ambulance_id, lock=False):

    query = db.query(Ambulance).filter_by(
        id=ambulance_id,
        hospital_id=hospital_id,
    )

    if lock:
        query = query.populate_existing().with_for_update()

    return query.first()


def assigned_driver(db, ambulance_id):

    return db.query(
        AmbulanceDriverAssignment
    ).filter_by(
        ambulance_id=ambulance_id
    ).first()


def legacy_busy(db, ambulance):

    normalized = func.replace(
        func.replace(
            func.upper(HospitalEmergencyAlert.ambulance_number),
            " ",
            "",
        ),
        "-",
        "",
    )

    return db.query(
        HospitalEmergencyAlert.id
    ).filter(
        HospitalEmergencyAlert.status == "DISPATCHED",
        normalized == ambulance.registration_key,
    ).first() is not None


def lock_hospital(db, hospital_id):

    return db.query(Hospital).filter_by(
        id=hospital_id,
        is_active=True,
    ).populate_existing().with_for_update().first()


@router.get("")
def list_ambulances(
    include_inactive: bool = False,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    query = db.query(
        Ambulance,
        AmbulanceDriverAssignment,
    ).outerjoin(
        AmbulanceDriverAssignment,
        AmbulanceDriverAssignment.ambulance_id == Ambulance.id,
    ).filter(
        Ambulance.hospital_id == hospital.id
    )

    if not include_inactive:
        query = query.filter(Ambulance.is_active.is_(True))

    from app.services.ambulance_readiness import ready_fleet
    rows = query.order_by(Ambulance.id).all()
    ready = ready_fleet(db, hospital)
    records = []
    for unit, assignment in rows:
        item = serialize(unit, assignment)
        driver = ready.get(unit.id)
        if driver and assignment and assignment.driver_user_id == driver.id:
            item.update(dispatch_ready=True, driver_name=driver.full_name, connectivity_status="ONLINE")
        records.append(item)

    return success_response(
        records,
        "Ambulance fleet retrieved",
    )


@router.post("", status_code=201)
def create_ambulance(
    body: AmbulanceCreate,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    if not lock_hospital(db, hospital.id):
        db.rollback()
        return error_response(
            "HOSPITAL_INACTIVE",
            "Hospital unavailable",
            403,
        )

    key = registration_key(body.registration_number)

    if len(key) < 3 or not any(c.isdigit() for c in key):
        db.rollback()
        return error_response(
            "INVALID_REGISTRATION",
            "Enter a valid vehicle registration",
            422,
        )

    ambulance = Ambulance(
        hospital_id=hospital.id,
        registration_number=body.registration_number.upper(),
        registration_key=key,
        display_name=body.display_name or None,
        ambulance_type=body.ambulance_type,
    )

    try:

        db.add(ambulance)
        db.commit()
        db.refresh(ambulance)

        return success_response(
            serialize(ambulance),
            "Ambulance registered successfully",
            201,
        )

    except IntegrityError:

        db.rollback()

        return error_response(
            "REGISTRATION_CONFLICT",
            "Ambulance registration is already in use",
            409,
        )


@router.get("/{ambulance_id}")
def ambulance_detail(
    ambulance_id: int,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    ambulance = owned(db, hospital.id, ambulance_id)

    if not ambulance:
        return error_response(
            "NOT_FOUND",
            "Ambulance not found",
            404,
        )

    return success_response(
        serialize(
            ambulance,
            assigned_driver(db, ambulance.id),
        )
    )


@router.patch("/{ambulance_id}")
def update_ambulance(
    ambulance_id: int,
    body: AmbulanceUpdate,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    if not lock_hospital(db, hospital.id):
        db.rollback()
        return error_response(
            "HOSPITAL_INACTIVE", "Hospital unavailable", 403
        )

    ambulance = owned(db, hospital.id, ambulance_id, lock=True)

    if not ambulance or not ambulance.is_active:
        db.rollback()
        return error_response(
            "NOT_FOUND", "Active ambulance not found", 404
        )

    changes = body.model_dump(exclude_unset=True)

    if not changes:
        db.rollback()
        return error_response(
            "EMPTY_UPDATE", "No changes provided", 422
        )

    if any(
        field in changes and changes[field] is None
        for field in ("ambulance_type", "fleet_status")
    ):
        db.rollback()
        return error_response(
            "INVALID_UPDATE", "Required fields cannot be null", 422
        )

    assignment = assigned_driver(db, ambulance.id)

    if (
        assignment
        or (active_reservation(db, ambulance_id=ambulance.id) or transfer_resource_is_busy(db, ambulance_id=ambulance.id))
        or legacy_busy(db, ambulance)
    ):
        db.rollback()
        return error_response(
            "AMBULANCE_ASSIGNED",
            "Resolve current assignment before editing",
            409,
        )

    for key, value in changes.items():
        setattr(ambulance, key, value)

    db.commit()
    db.refresh(ambulance)

    return success_response(
        serialize(ambulance),
        "Ambulance updated",
    )


@router.delete("/{ambulance_id}")
def deactivate_ambulance(
    ambulance_id: int,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    if not lock_hospital(db, hospital.id):
        db.rollback()
        return error_response(
            "HOSPITAL_INACTIVE", "Hospital unavailable", 403
        )

    ambulance = owned(db, hospital.id, ambulance_id, lock=True)

    if not ambulance:
        db.rollback()
        return error_response(
            "NOT_FOUND", "Ambulance not found", 404
        )

    if not ambulance.is_active:
        return success_response(
            serialize(ambulance),
            "Ambulance already inactive",
        )

    if (
        assigned_driver(db, ambulance.id)
        or (active_reservation(db, ambulance_id=ambulance.id) or transfer_resource_is_busy(db, ambulance_id=ambulance.id))
        or legacy_busy(db, ambulance)
    ):
        db.rollback()
        return error_response(
            "AMBULANCE_ASSIGNED",
            "Resolve current assignment before deactivation",
            409,
        )

    ambulance.is_active = False
    ambulance.fleet_status = "OUT_OF_SERVICE"

    db.commit()
    db.refresh(ambulance)

    return success_response(
        serialize(ambulance),
        "Ambulance deactivated",
    )
