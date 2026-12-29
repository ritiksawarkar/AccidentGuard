from app.services.ambulance_reservations import active_reservation, registered_ambulance_exists, managed_hospital, managed_dispatch_exists
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from datetime import datetime
import math
from typing import List, Optional
from app.database import get_db
from app.models import Hospital, HospitalEmergencyAlert, Accident, Vehicle, User, Notification
from app.schemas.hospital import (
    HospitalRegister, HospitalLogin, HospitalResponse,
    AmbulanceDispatch, HospitalFleetUpdate, EmergencyAlertResponse, VictimInfo
)
from app.utils.security import hash_password, verify_password, create_access_token
from app.utils.response import success_response, error_response
from app.utils.geo import calculate_distance
from app.dependencies import get_current_hospital
from app.routers import routing

router = APIRouter(prefix="/api/hospitals", tags=["Hospital Operations"])

def format_alert_response(alert: HospitalEmergencyAlert, db: Session) -> dict:
    accident = alert.accident
    vehicle = db.query(Vehicle).filter(Vehicle.id == accident.vehicle_id).first()
    owner = db.query(User).filter(User.id == vehicle.user_id).first() if vehicle else None

    # Calculate damage severity text if not set
    impact = accident.impact_g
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

    victim_data = {
        "user_name": owner.full_name if owner else None,
        "user_phone": owner.phone_number if owner else None,
        "user_email": owner.email if owner else None,
        "vehicle_name": vehicle.name if vehicle else None,
        "vehicle_number": vehicle.vehicle_number if vehicle else None,
        "device_id": vehicle.device_id if vehicle else None
    }

    return {
        "id": alert.id,
        "hospital_id": alert.hospital_id,
        "accident_id": alert.accident_id,
        "status": alert.status,
        "route_profile": routing.roads.profile if routing.alert_can_route(alert.status, accident.status) else "inactive",
        "damage_severity": alert.damage_severity or severity,
        "latitude": accident.latitude,
        "longitude": accident.longitude,
        "impact_g": accident.impact_g,
        "date_str": accident.date_str,
        "time_str": accident.time_str,
        "maps_url": (
            f"https://www.google.com/maps/search/?api=1&query={accident.latitude},{accident.longitude}"
            if accident.latitude is not None and accident.longitude is not None
            else None
        ),
        "victim": victim_data,
        "ambulance_number": alert.ambulance_number,
        "driver_name": alert.driver_name,
        "driver_phone": alert.driver_phone,
        "eta_minutes": alert.eta_minutes,
        "notes": alert.notes,
        "dispatched_at": alert.dispatched_at.isoformat() if alert.dispatched_at else None,
        "admitted_at": alert.admitted_at.isoformat() if alert.admitted_at else None,
        "created_at": alert.created_at.isoformat() if alert.created_at else None
    }

@router.get("/nearby")
def get_nearby_hospitals(
    lat: float,
    lon: float,
    radius_km: float = 10.0,
    db: Session = Depends(get_db)
):
    """Fetch active hospitals near the given coordinates."""
    hospitals = db.query(Hospital).filter(Hospital.is_active == True).all()
    results = []
    for h in hospitals:
        if h.latitude is None or h.longitude is None:
            continue
        dist = calculate_distance(lat, lon, h.latitude, h.longitude)
        if dist <= radius_km:
            h_data = HospitalResponse.model_validate(h).model_dump()
            h_data["distance_km"] = round(dist, 2)
            results.append(h_data)
            
    # Sort by distance
    results.sort(key=lambda x: x["distance_km"])
    
    return success_response(data=results, message=f"Found {len(results)} hospitals within {radius_km}km")

@router.post("/register")
def register_hospital(hospital_in: HospitalRegister, db: Session = Depends(get_db)):
    # Check for existing hospital
    existing = db.query(Hospital).filter(Hospital.email == hospital_in.email).first()
    if existing:
        return error_response("EMAIL_EXISTS", "Hospital with this email already exists", status_code=status.HTTP_400_BAD_REQUEST)

    try:
        hospital = Hospital(
            name=hospital_in.name,
            email=hospital_in.email,
            phone_number=hospital_in.phone_number,
            password_hash=hash_password(hospital_in.password),
            address=hospital_in.address,
            city=hospital_in.city,
            latitude=hospital_in.latitude,
            longitude=hospital_in.longitude,
            total_ambulances=hospital_in.total_ambulances,
            available_ambulances=hospital_in.available_ambulances,
            is_active=True
        )
        db.add(hospital)
        db.commit()
        db.refresh(hospital)

        token = create_access_token(data={"sub": hospital.email, "role": "hospital", "hospital_id": hospital.id})
        hospital_data = HospitalResponse.model_validate(hospital).model_dump()

        return success_response(
            data={"access_token": token, "token_type": "bearer", "hospital": hospital_data},
            message="Hospital registered successfully",
            status_code=status.HTTP_201_CREATED
        )
    except IntegrityError:
        db.rollback()
        return error_response("EMAIL_EXISTS", "A hospital with this email is already registered.", status_code=status.HTTP_400_BAD_REQUEST)
    except Exception:
        db.rollback()
        return error_response("SERVER_ERROR", "An unexpected error occurred during hospital registration.", status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

@router.post("/login")
def login_hospital(credentials: HospitalLogin, db: Session = Depends(get_db)):
    hospital = db.query(Hospital).filter(Hospital.email == credentials.email).first()
    
    if not hospital or not verify_password(credentials.password, hospital.password_hash):
        return error_response("INVALID_CREDENTIALS", "Invalid email or password", status_code=status.HTTP_401_UNAUTHORIZED)
        
    if not hospital.is_active:
        return error_response("ACCOUNT_INACTIVE", "This hospital account is inactive. Please contact system admin.", status_code=status.HTTP_403_FORBIDDEN)
    
    token = create_access_token(data={"sub": hospital.email, "role": "hospital", "hospital_id": hospital.id})
    hospital_data = HospitalResponse.model_validate(hospital).model_dump()
    
    return success_response(
        data={"access_token": token, "token_type": "bearer", "hospital": hospital_data},
        message="Hospital login successful"
    )

@router.get("/me")
def get_hospital_me(current_hospital: Hospital = Depends(get_current_hospital)):
    hospital_data = HospitalResponse.model_validate(current_hospital).model_dump()
    return success_response(data=hospital_data, message="Hospital details fetched successfully")

@router.get("/alerts")
def get_emergency_alerts(current_hospital: Hospital = Depends(get_current_hospital), db: Session = Depends(get_db)):
    alerts = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.hospital_id == current_hospital.id
    ).order_by(HospitalEmergencyAlert.created_at.desc()).all()

    formatted_alerts = [format_alert_response(a, db) for a in alerts]
    return success_response(data=formatted_alerts, message="Emergency alerts retrieved successfully")

@router.get("/alerts/{alert_id}")
def get_alert_detail(alert_id: int, current_hospital: Hospital = Depends(get_current_hospital), db: Session = Depends(get_db)):
    alert = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.id == alert_id,
        HospitalEmergencyAlert.hospital_id == current_hospital.id
    ).first()
    if not alert:
        return error_response("NOT_FOUND", "Emergency alert not found", status_code=404)

    data = format_alert_response(alert, db)
    return success_response(data=data, message="Alert details retrieved")

def lock_assignment(db, alert, hospital):
    # Serialize competing responses and refresh objects loaded during authentication.
    accident = db.query(Accident).filter_by(id=alert.accident_id).populate_existing().with_for_update().one()
    db.refresh(alert, with_for_update=True)
    db.refresh(hospital, with_for_update=True)
    return accident


@router.post("/alerts/{alert_id}/dispatch")
def dispatch_ambulance(
    alert_id: int,
    dispatch_in: AmbulanceDispatch,
    current_hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db)
):
    alert = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.id == alert_id,
        HospitalEmergencyAlert.hospital_id == current_hospital.id
    ).first()
    if not alert:
        return error_response("NOT_FOUND", "Emergency alert not found", status_code=404)

    accident = lock_assignment(db, alert, current_hospital)
    if alert.status != "PENDING" or accident.status not in ("pending", "emergency_sent"):
        return error_response("INVALID_STATE", "Emergency is no longer pending", 409)
    available = current_hospital.available_ambulances
    if available is None or available <= 0 or current_hospital.total_ambulances is None or available > current_hospital.total_ambulances:
        return error_response("FLEET_UNAVAILABLE", "No confirmed ambulance capacity", 409)

    if managed_hospital(db, current_hospital.id):
        db.rollback()
        return error_response(
            "REGISTERED_FLEET_REQUIRED",
            "Use the registered ambulance dispatch workflow",
            409,
        )

    if active_reservation(db, accident_id=accident.id):
        db.rollback()
        return error_response(
            "ACTIVE_RESCUE",
            "Emergency already has a reserved ambulance",
            409,
        )

    registration = dispatch_in.ambulance_number.upper()

    if registered_ambulance_exists(db, registration):
        db.rollback()
        return error_response(
            "REGISTERED_AMBULANCE_REQUIRED",
            "Registered ambulance requires the managed dispatch workflow",
            409,
        )
    normalized = func.replace(func.replace(func.upper(HospitalEmergencyAlert.ambulance_number), " ", ""), "-", "")
    busy = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.hospital_id == current_hospital.id,
        HospitalEmergencyAlert.status == "DISPATCHED",
        normalized == registration.replace(" ", "").replace("-", ""),
    ).with_for_update().first()
    if busy:
        return error_response("UNIT_BUSY", "Ambulance is already assigned", 409)

    alert.status = "DISPATCHED"
    alert.ambulance_number = registration
    alert.driver_name = dispatch_in.driver_name
    alert.driver_phone = dispatch_in.driver_phone
    alert.eta_minutes = dispatch_in.eta_minutes
    alert.notes = dispatch_in.notes or None
    alert.dispatched_at = datetime.utcnow()
    current_hospital.available_ambulances -= 1
    accident.status = "ambulance_dispatched"
    db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.accident_id == accident.id,
        HospitalEmergencyAlert.id != alert.id,
        HospitalEmergencyAlert.status == "PENDING",
    ).update({"status": "ASSIGNED_ELSEWHERE"}, synchronize_session=False)
    db.commit()
    db.refresh(alert)

    data = format_alert_response(alert, db)
    return success_response(data=data, message="Dispatch recorded")

@router.put("/fleet")
@router.patch("/fleet")
def update_hospital_fleet(
    fleet_in: HospitalFleetUpdate,
    current_hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db)
):
    db.refresh(current_hospital, with_for_update=True)
    total = fleet_in.total_ambulances if fleet_in.total_ambulances is not None else current_hospital.total_ambulances
    available = fleet_in.available_ambulances if fleet_in.available_ambulances is not None else current_hospital.available_ambulances
    if total is None or available is None or available > total:
        return error_response("INVALID_FLEET", "Provide valid total and available counts", 422)
    assigned = db.query(HospitalEmergencyAlert).filter_by(hospital_id=current_hospital.id, status="DISPATCHED").count()
    if available + assigned > total:
        return error_response("INVALID_FLEET", "Fleet has active dispatches", 409)
    current_hospital.total_ambulances = total
    current_hospital.available_ambulances = available
    db.commit()
    db.refresh(current_hospital)
    data = HospitalResponse.model_validate(current_hospital).model_dump()
    return success_response(data=data, message="Ambulance fleet status updated successfully")

@router.post("/alerts/{alert_id}/admit")
def admit_patient(
    alert_id: int,
    notes: Optional[dict] = None,
    current_hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db)
):
    alert = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.id == alert_id,
        HospitalEmergencyAlert.hospital_id == current_hospital.id
    ).first()
    if not alert:
        return error_response("NOT_FOUND", "Emergency alert not found", status_code=404)

    if notes and "notes" in notes and (
        not isinstance(notes["notes"], str) or len(notes["notes"]) > 10000
    ):
        return error_response("INVALID_NOTES", "Admission notes must be text up to 10000 characters", 422)
    accident = lock_assignment(db, alert, current_hospital)
    if managed_dispatch_exists(db, accident.id):
        db.rollback()
        return error_response(
            "MANAGED_HANDOVER_REQUIRED",
            "Complete the managed rescue handover workflow",
            409,
        )

    if alert.status == "ADMITTED":
        return success_response(format_alert_response(alert, db), "Already admitted")
    if alert.status != "DISPATCHED" or not accident.status.startswith("ambulance_dispatched"):
        return error_response("INVALID_STATE", "Admission requires this hospital's active dispatch", 409)
    alert.status = "ADMITTED"
    alert.admitted_at = datetime.utcnow()
    if notes and "notes" in notes:
        alert.notes = notes["notes"]

    # Free up ambulance
    if (current_hospital.available_ambulances is not None and current_hospital.total_ambulances is not None
            and current_hospital.available_ambulances < current_hospital.total_ambulances):
        current_hospital.available_ambulances += 1

    accident.status = "patient_admitted"

    db.commit()
    db.refresh(alert)

    data = format_alert_response(alert, db)
    return success_response(data=data, message="Admission recorded")

@router.get("/stats")
def get_hospital_stats(current_hospital: Hospital = Depends(get_current_hospital), db: Session = Depends(get_db)):
    total = db.query(HospitalEmergencyAlert).filter(HospitalEmergencyAlert.hospital_id == current_hospital.id).count()
    pending = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.hospital_id == current_hospital.id,
        HospitalEmergencyAlert.status == "PENDING"
    ).count()
    dispatched = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.hospital_id == current_hospital.id,
        HospitalEmergencyAlert.status == "DISPATCHED"
    ).count()
    admitted = db.query(HospitalEmergencyAlert).filter(
        HospitalEmergencyAlert.hospital_id == current_hospital.id,
        HospitalEmergencyAlert.status == "ADMITTED"
    ).count()

    stats = {
        "hospital_name": current_hospital.name,
        "total_emergencies": total,
        "pending_emergencies": pending,
        "active_dispatches": dispatched,
        "admitted_patients": admitted,
        "total_ambulances": current_hospital.total_ambulances,
        "available_ambulances": current_hospital.available_ambulances
    }
    from app.models import Ambulance
    from app.services.ambulance_readiness import ready_fleet
    registered = db.query(Ambulance).filter_by(hospital_id=current_hospital.id)
    if registered.first() is not None:
        stats["total_ambulances"] = registered.filter_by(is_active=True).count()
        stats["available_ambulances"] = len(ready_fleet(db, current_hospital))
    return success_response(data=stats, message="Hospital stats fetched")
