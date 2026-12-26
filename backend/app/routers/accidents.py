
from fastapi import APIRouter, Depends
import logging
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
from app.schemas.accident import AccidentCreate, AccidentResponse
from app.utils.response import success_response, error_response
from app.dependencies import get_current_user
from app.routers import routing
from app.services.notification_service import NotificationService
from app.services.call_orchestration_service import CallOrchestrationService

router = APIRouter(prefix="/api/accidents", tags=["Accidents"])


def accident_data(db, accident):
    data = AccidentResponse.model_validate(accident).model_dump()
    if accident.status != "cancelled":
        data["call_session_id"] = db.query(EmergencyCallSession.id).filter(
            EmergencyCallSession.accident_id == accident.id,
            EmergencyCallSession.status.in_(["RINGING", "CONNECTING", "CONNECTED"]),
        ).scalar()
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
    return data


def notify_recipients(db, accident_id, owner, location=None, cancelled=False):
    # Provider acknowledgement is distinct from a device delivery receipt.
    contacts = db.query(User).join(
        EmergencyContact, EmergencyContact.contact_user_id == User.id
    ).filter(EmergencyContact.user_id == owner.id,
             EmergencyContact.status == "ACCEPTED", User.is_active.is_(True),
             User.id != owner.id).all()
    for recipient in [owner, *contacts]:
        if not cancelled and db.get(Accident, accident_id, populate_existing=True).status == "cancelled":
            break
        entry = Notification(
            accident_id=accident_id, recipient_phone=recipient.phone_number,
            message_body="Emergency cancellation" if cancelled else "Emergency alert",
            status="queued", sent_at=None,
        )
        db.add(entry)
        db.commit()
        entry_id = entry.id
        accepted = False
        try:
            if recipient.fcm_token:
                params = dict(db=db, token=recipient.fcm_token, accident_id=accident_id,
                              victim_name="You" if owner.id == recipient.id else owner.full_name)
                if cancelled:
                    accepted = NotificationService.send_accident_cancellation(**params)
                else:
                    accepted = NotificationService.send_accident_alert(location_text=location, **params)
        except Exception:
            db.rollback()
            logging.warning("Provider failure for notification %s", entry_id)
        entry = db.get(Notification, entry_id)
        entry.status = "provider_accepted" if accepted else "failed"
        entry.sent_at = datetime.utcnow() if accepted else None
        db.commit()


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
            Vehicle.id == accident_in.vehicle_id,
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

    def replay():
        existing = db.query(Accident).filter_by(request_id=accident_in.request_id).first()
        if existing is None:
            return None
        if existing.vehicle_id != vehicle.id:
            return error_response("REQUEST_CONFLICT", "Request ID already in use", 409)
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
        location_source=accident_in.location_source if accident_in.latitude is not None else None,
        date_str=date_str,
        time_str=time_str,
        latitude=accident_in.latitude,
        longitude=accident_in.longitude,
        impact_g=impact,
        status="pending",
    )
    location_text = (
        f"{accident_in.latitude}, {accident_in.longitude}"
        if accident_in.latitude is not None
        else "GPS location unavailable"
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

        db.commit()
        db.refresh(accident)

    except IntegrityError:
        db.rollback()
        if accident_in.request_id:
            previous = replay()
            if previous is not None:
                return previous
        raise

    owner = current_user
    call_session = None
    try:
        call_session = CallOrchestrationService.initiate_emergency_call(db, accident.id)
    except Exception:
        db.rollback()
        logging.warning("Call initiation failed for incident %s", accident.id)
    try:
        notify_recipients(db, accident.id, owner, location_text)
    except Exception:
        db.rollback()
        logging.warning("Notification processing failed for incident %s", accident.id)

    db.refresh(accident)
    data = accident_data(db, accident)
    # Add call details for victim to join immediately
    if call_session:
        db.refresh(call_session)
    if (call_session and accident.status != "cancelled"
            and call_session.status in ("RINGING", "CONNECTING", "CONNECTED")):
        from app.services.livekit_service import livekit_service
        from app.config import settings
        
        data["call_session_id"] = call_session.id
        data["livekit_url"] = settings.LIVEKIT_URL
        try:
            data["livekit_token"] = livekit_service.generate_token(
                room_name=call_session.livekit_room_name,
                participant_identity=str(owner.id),
                participant_name=owner.full_name
            )
        except Exception:
            data.pop("call_session_id", None)
            data.pop("livekit_url", None)
            logging.warning("Call credentials unavailable")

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
    if accident.status == "cancelled":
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
    db.commit()
    try:
        CallOrchestrationService.cancel_call_session(db, accident_id)
    except Exception:
        db.rollback()
        logging.warning("Call cancellation failed for incident %s", accident_id)
    try:
        notify_recipients(db, accident_id, current_user, cancelled=True)
    except Exception:
        db.rollback()
        logging.warning("Cancellation notification processing failed")
    return success_response(accident_data(db, accident), "Emergency cancelled")
