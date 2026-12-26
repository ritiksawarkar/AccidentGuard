from datetime import datetime, timedelta
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import SensorReading, Vehicle
from app.schemas.sensor import SensorCreate, SensorResponse, VehicleTelemetryCreate
from app.utils.response import success_response, error_response
from app.dependencies import get_current_user
from app.models import User

router = APIRouter(prefix="/api", tags=["Sensors"])

@router.post("/sensors")
def record_sensor_reading(
    sensor_in: SensorCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    vehicle = db.query(Vehicle).filter(
        Vehicle.id == sensor_in.vehicle_id,
        Vehicle.user_id == current_user.id,
    ).first()
    if not vehicle:
        return error_response("NOT_FOUND", "Vehicle not found", status_code=404)
    
    # Calculate safety status based on obstacle distance threshold
    dist = sensor_in.obstacle_distance
    if dist < 10:
        status_text = "CRITICAL"
    elif dist <= 20:
        status_text = "DANGER"
    elif dist <= 50:
        status_text = "WARNING"
    else:
        status_text = "SAFE"

    reading = SensorReading(
        vehicle_id=sensor_in.vehicle_id,
        obstacle_distance=sensor_in.obstacle_distance,
        acceleration_g=sensor_in.acceleration_g,
        gyroscope_rad_s=sensor_in.gyroscope_rad_s,
        status=status_text
    )
    db.add(reading)
    db.commit()
    db.refresh(reading)
    
    data = SensorResponse.model_validate(reading).model_dump()
    return success_response(data=data, message="Sensor reading recorded successfully", status_code=201)

@router.post("/vehicles/{vehicle_id}/sensors")
def record_vehicle_telemetry(
    vehicle_id: int,
    payload: VehicleTelemetryCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    vehicle = db.query(Vehicle).filter(
        Vehicle.id == vehicle_id,
        Vehicle.user_id == current_user.id,
    ).first()
    if not vehicle:
        return error_response("NOT_FOUND", "Vehicle not found", status_code=404)

    dist = payload.distance
    impact = payload.impact_g
    gyro = payload.gyroscope_rad_s

    if dist < 10:
        status_text = "CRITICAL"
    elif dist <= 20:
        status_text = "DANGER"
    elif dist <= 50:
        status_text = "WARNING"
    else:
        status_text = "SAFE"

    reading = SensorReading(
        vehicle_id=vehicle_id,
        obstacle_distance=dist,
        acceleration_g=impact,
        gyroscope_rad_s=gyro,
        status=status_text
    )
    db.add(reading)

    # Also update GPS if latitude & longitude provided
    lat = payload.latitude
    lng = payload.longitude
    if lat is not None and lng is not None:
        from app.models import GpsLocation
        gps = GpsLocation(
            vehicle_id=vehicle_id,
            latitude=lat,
            longitude=lng,
            speed=payload.speed
        )
        db.add(gps)
    elif lat is not None or lng is not None:
        return error_response("INVALID_GPS", "Latitude and longitude must be provided together", status_code=422)

    db.commit()
    db.refresh(reading)
    data = SensorResponse.model_validate(reading).model_dump()
    return success_response(data=data, message="Telemetry recorded successfully", status_code=201)

@router.get("/vehicles/{vehicle_id}/sensors/latest")
def get_latest_sensor_reading(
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

    reading = db.query(SensorReading).filter(SensorReading.vehicle_id == vehicle_id).order_by(SensorReading.timestamp.desc()).first()
    if not reading:
        return error_response("SENSOR_UNAVAILABLE", "No sensor reading has been recorded for this vehicle", status_code=404)
    
    if reading.timestamp is None or not timedelta(0) <= datetime.utcnow() - reading.timestamp <= timedelta(seconds=15):
        return error_response("STALE_TELEMETRY", "No recent reading available", status_code=404)
    data = SensorResponse.model_validate(reading).model_dump()
    return success_response(data=data, message="Latest sensor reading retrieved")
