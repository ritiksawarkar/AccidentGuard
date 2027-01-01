from app.services.ambulance_reservations import active_reservation

from fastapi import APIRouter, Depends
import hashlib
import json
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from datetime import datetime

from app.database import get_db
from app.models import (
    Accident,
    EmergencyCallSession,
    Vehicle,
    EmergencyContact,
    Notification,
    User,
    Hospital,
    HospitalEmergencyAlert,
)
from app.schemas.accident import AccidentCreate, AccidentResponse, HistoryQuery, CauseUpdate
from app.services import accident_history as records
from app.utils.response import success_response, error_response
from app.dependencies import get_current_user
from app.routers import routing
from app.services.call_orchestration_service import queue, ACTIVE
from app.services.call_orchestration_service import CallOrchestrationService

router = APIRouter(prefix="/api/accidents", tags=["Accidents"])


def accident_data(db, accident):
    data = AccidentResponse.model_validate(accident).model_dump()
    assignments = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.accident_id == accident.id,
        HospitalEmergencyAlert.status.in_(["DISPATCHED", "ADMITTED"]),
    ).order_by(HospitalEmergencyAlert.id).limit(2).all()
    assignment = assignments[0] if assignments else None
    # Convey eligibility/profile changes through normal history sync without routing.
    data["route_profile"] = "inactive"
    if (len(assignments) == 1 and assignment.status == "DISPATCHED"
            and assignment.hospital.is_active and accident.status.startswith("ambulance_dispatched")):
        data["route_profile"] = routing.roads.profile
    if assignment:
        data.update(response_hospital=assignment.hospital.name,
                    response_hospital_id=assignment.hospital_id,
                    hospital_latitude=assignment.hospital.latitude,
                    hospital_longitude=assignment.hospital.longitude,
                    ambulance_number=assignment.ambulance_number,
                    driver_name=assignment.driver_name, driver_phone=assignment.driver_phone,
                    eta_minutes=assignment.eta_minutes, dispatched_at=assignment.dispatched_at,
                    admitted_at=assignment.admitted_at)
    call = db.query(EmergencyCallSession).filter(
        EmergencyCallSession.accident_id == accident.id,
        EmergencyCallSession.workflow_slot.in_(("emergency:1", "emergency:2", "emergency:3"))
    ).order_by(EmergencyCallSession.id.desc()).first()
    if call and call.status in ACTIVE and accident.status != "cancelled":
        data["call_session_id"] = call.id
    data["call_status"] = call.status if call else None
    data["call_outcome"] = call.failure_reason if call else None
    return data


def get_user_accident(
        accident_id: int,
        current_user: User,
        db: Session,
):
    """Return an accident only when it belongs to the current user's vehicle."""
    return (
        db.query(Accident)
        .join(Vehicle, Accident.vehicle_id == Vehicle.id)
        .filter(
            Accident.id == accident_id,
            Vehicle.user_id == current_user.id,
            )
        .first()
    )


@router.post("")
@router.post("/report")
def record_accident(
        accident_in: AccidentCreate,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
):
    vehicle = (
        db.query(Vehicle)
        .filter(
            Vehicle.id == accident_in.vehicle_id, Vehicle.is_active.is_(True),
            Vehicle.user_id == current_user.id,
        )
        .first()
    )

    if not vehicle:
        return error_response(
            "NOT_FOUND",
            "Vehicle not found",
            status_code=404,
        )

    # Preserve the exact pre-history digest for already persisted Android retry operations.
    fields = accident_in.model_dump()
    if fields["event_type"] is None:
        fields.pop("event_type")
    digest = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    login = getattr(current_user, "login_id", None)

    def replay():
        existing = db.query(Accident).filter_by(request_id=accident_in.request_id).first()
        if existing is None:
            return None
        db.refresh(existing, with_for_update=True)
        if existing.vehicle_id != vehicle.id or (existing.request_digest and existing.request_digest != digest):
            return error_response("REQUEST_CONFLICT", "Request ID already in use", 409)
        if not existing.request_digest and any(getattr(existing, field) != getattr(accident_in, field)
                for field in ("latitude", "longitude", "location_source", "impact_g")):
            return error_response("REQUEST_CONFLICT", "Legacy emergency differs", 409)
        CallOrchestrationService.stage(db, existing, login)
        db.commit()
        return success_response(accident_data(db, existing), "Existing emergency retrieved")

    if accident_in.request_id:
        previous = replay()
        if previous is not None:
            return previous

    now = datetime.utcnow()
    date_str = accident_in.date_str or now.strftime("%d %B %Y")
    time_str = accident_in.time_str or now.strftime("%I:%M %p")

    impact = accident_in.impact_g

    if impact is None:
        severity = "Impact measurement unavailable"
    elif impact >= 8.0:
        severity = "Critical / High Rollover Risk"
    elif impact >= 5.0:
        severity = "Severe Collision"
    elif impact >= 2.5:
        severity = "Moderate Impact"
    else:
        severity = "Minor Impact"

    accident = Accident(
        vehicle_id=vehicle.id,
        request_id=accident_in.request_id,
        request_digest=digest,
        event_type=accident_in.event_type,
        location_source=accident_in.location_source if accident_in.latitude is not None else None,
        date_str=date_str,
        time_str=time_str,
        latitude=accident_in.latitude,
        longitude=accident_in.longitude,
        impact_g=impact,
        status="pending",
    )
    try:
        db.add(accident)
        db.flush()

        hospitals = (
            db.query(Hospital)
            .filter(Hospital.is_active.is_(True))
            .all()
        )

        for hospital in hospitals:
            db.add(
                HospitalEmergencyAlert(
                    hospital_id=hospital.id,
                    accident_id=accident.id,
                    status="PENDING",
                    damage_severity=severity,
                )
            )

        CallOrchestrationService.stage(db, accident, login)
        db.commit()
        db.refresh(accident)

    except IntegrityError:
        db.rollback()
        if accident_in.request_id:
            previous = replay()
            if previous is not None:
                return previous
        raise

    data = accident_data(db, accident)
    return success_response(
        data=data,
        message="Emergency recorded",
        status_code=201,
    )


@router.get("")
def list_accidents(
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
):
    user_vehicle_ids = [
        vehicle.id for vehicle in current_user.vehicles
    ]

    if not user_vehicle_ids:
        return success_response(
            data=[],
            message="No accidents recorded",
        )

    accidents = (
        db.query(Accident)
        .filter(Accident.vehicle_id.in_(user_vehicle_ids))
        .order_by(Accident.timestamp.desc())
        .all()
    )

    data = [
        accident_data(db, accident)
        for accident in accidents
    ]

    return success_response(
        data=data,
        message="Accidents retrieved successfully",
    )


def private_record(data):
    response = success_response(data)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@router.post("/history/search")
def search_history(criteria: HistoryQuery, current_user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    return private_record(records.search(db, current_user.id, criteria))


@router.get("/{accident_id}/report")
def accident_report(accident_id: int, current_user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    record = records.report(db, current_user.id, accident_id)
    if not record:
        return error_response("NOT_FOUND", "Report unavailable", 404)
    return private_record(record)


@router.patch("/{accident_id}/cause")
def report_cause(accident_id: int, update: CauseUpdate, current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    row = records.owned(db, current_user.id).filter(Accident.id == accident_id).with_for_update().first()
    if not row:
        return error_response("NOT_FOUND", "Report unavailable", 404)
    accident = row[0]
    if (accident.status not in ("cancelled", "patient_admitted")
            or accident.event_type in ("test", "manual_sos")
            or (update.cause == "false_alarm" and accident.status != "cancelled")):
        return error_response("UNAVAILABLE", "This event cannot be edited", 409)
    accident.reported_cause = None if update.cause == "unspecified" else update.cause
    db.commit()
    return private_record({"id": accident_id})


@router.get("/{accident_id}")
def get_accident_detail(
        accident_id: int,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
):
    accident = get_user_accident(accident_id, current_user, db)

    if not accident:
        return error_response(
            "NOT_FOUND",
            "Accident record not found",
            status_code=404,
        )

    data = accident_data(db, accident)

    return success_response(
        data=data,
        message="Accident details retrieved successfully",
    )


@router.put("/{accident_id}/cancel")
def cancel_accident_alert(
        accident_id: int,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
):
    accident = get_user_accident(accident_id, current_user, db)

    if not accident:
        return error_response(
            "NOT_FOUND",
            "Accident record not found",
            status_code=404,
        )

    # All hospital transitions lock the parent incident first.
    db.refresh(accident, with_for_update=True)

    if active_reservation(db, accident_id=accident.id):
        db.rollback()
        return error_response(
            "ACTIVE_RESCUE",
            "An active rescue must be resolved before cancellation",
            409,
        )

    if accident.status == "cancelled":
        CallOrchestrationService.cancel_call_session(db, accident_id)
        db.commit()
        return success_response(accident_data(db, accident), "Already cancelled")
    if accident.status == "patient_admitted":
        return error_response("INVALID_STATE", "Patient has already been admitted", 409)

    alerts = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.accident_id == accident.id
    ).order_by(HospitalEmergencyAlert.hospital_id).with_for_update().all()
    for alert in alerts:
        if alert.status == "DISPATCHED":
            hospital = db.query(Hospital).filter_by(id=alert.hospital_id).with_for_update().one()
            if (hospital.available_ambulances is not None and hospital.total_ambulances is not None
                    and hospital.available_ambulances < hospital.total_ambulances):
                hospital.available_ambulances += 1
        if alert.status in ("PENDING", "DISPATCHED"):
            alert.status = "CANCELLED"
    accident.status = "cancelled"
    accident.cancelled_at = datetime.utcnow()
    call = CallOrchestrationService.cancel_call_session(db, accident_id)
    if call:
        queue(db, call, "ACCIDENT_CANCELLED", [p.user_id for p in call.participants], alert=True)
    db.commit()
    return success_response(accident_data(db, accident), "Emergency cancelled")


@router.get("/request/{request_id}")
def lookup_report(request_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    record = db.query(Accident).join(Vehicle).filter(Accident.request_id == request_id,
                                                    Vehicle.user_id == current_user.id).first()
    if not record:
        return error_response("NOT_FOUND", "No confirmed report found", 404)
    return success_response(accident_data(db, record))
