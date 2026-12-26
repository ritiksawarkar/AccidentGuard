from datetime import datetime, timedelta
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import GpsLocation, Vehicle
from app.schemas.gps import GpsCreate, GpsResponse
from app.utils.response import success_response, error_response
from app.dependencies import get_current_user
from app.models import User

router = APIRouter(prefix="/api", tags=["GPS"])

@router.post("/gps")
def update_gps_location(
    gps_in: GpsCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    vehicle = db.query(Vehicle).filter(
        Vehicle.id == gps_in.vehicle_id,
        Vehicle.user_id == current_user.id,
    ).first()
    if not vehicle:
        return error_response("NOT_FOUND", "Vehicle not found", status_code=404)
    
    location = GpsLocation(
        vehicle_id=gps_in.vehicle_id,
        latitude=gps_in.latitude,
        longitude=gps_in.longitude,
        speed=gps_in.speed
    )
    db.add(location)
    db.commit()
    db.refresh(location)
    
    data = GpsResponse.model_validate(location).model_dump()
    return success_response(data=data, message="GPS location updated successfully", status_code=201)

@router.get("/vehicles/{vehicle_id}/location")
def get_latest_location(
    vehicle_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    vehicle = db.query(Vehicle).filter(
        Vehicle.id == vehicle_id,
        Vehicle.user_id == current_user.id,
    ).first()
    if not vehicle:
        return error_response("NOT_FOUND", "Vehicle not found", status_code=404)

    location = db.query(GpsLocation).filter(GpsLocation.vehicle_id == vehicle_id).order_by(GpsLocation.timestamp.desc()).first()
    if not location:
        return error_response("GPS_UNAVAILABLE", "No GPS fix has been recorded for this vehicle", status_code=404)
    
    if location.timestamp is None or not timedelta(0) <= datetime.utcnow() - location.timestamp <= timedelta(seconds=15):
        return error_response("STALE_TELEMETRY", "No recent location available", status_code=404)
    data = GpsResponse.model_validate(location).model_dump()
    return success_response(data=data, message="Latest GPS location retrieved")

@router.get("/vehicles/{vehicle_id}/locations")
def get_location_history(
    vehicle_id: int,
    limit: int = 50,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    vehicle = db.query(Vehicle).filter(
        Vehicle.id == vehicle_id,
        Vehicle.user_id == current_user.id,
    ).first()
    if not vehicle:
        return error_response("NOT_FOUND", "Vehicle not found", status_code=404)

    locations = db.query(GpsLocation).filter(GpsLocation.vehicle_id == vehicle_id).order_by(GpsLocation.timestamp.desc()).limit(limit).all()
    data = [GpsResponse.model_validate(loc).model_dump() for loc in locations]
    return success_response(data=data, message="GPS history retrieved successfully")
