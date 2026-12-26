"""Resolve both endpoints from authorized database records, never client coordinates."""
from dataclasses import asdict, dataclass
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_hospital, get_current_user
from app.models import Accident, Hospital, HospitalEmergencyAlert, User, Vehicle
from app.services.road_routing import Point, RoadRouter, FRESH_SECONDS, Unavailable
from app.services.ors_routing import OrsRouter
from app.utils.response import success_response

router = APIRouter(prefix="/api", tags=["Road routing"])


def configured_router(config):
    provider = config.ROUTING_PROVIDER.strip().lower()
    retention = getattr(config, "ROUTING_CACHE_RETENTION_SECONDS", 3600)
    if provider == "ors":
        return OrsRouter(config.ORS_API_URL, config.ORS_API_KEY,
                         config.ORS_RATE_LIMIT_PER_MINUTE, config.ORS_DAILY_REQUEST_LIMIT,
                         retention=retention)
    if provider == "osrm":
        return RoadRouter(config.ROUTING_PROVIDER_URL, retention=retention)
    return RoadRouter()  # Fail closed for unknown selectors.


roads = configured_router(settings)


def alert_can_route(alert_status, incident_status):
    return ((alert_status == "PENDING" and incident_status in ("pending", "emergency_sent")) or
            (alert_status == "DISPATCHED" and incident_status.startswith("ambulance_dispatched")))


@dataclass(frozen=True)
class IncidentPlan:
    accident_id: int
    hospital_id: Optional[int]
    source: Optional[Point]
    destination: Optional[Point]
    reason: Optional[str] = None


def resolve(db, incident, hospital):
    try:
        if not incident:
            raise HTTPException(404, "Incident unavailable")
        def location(record):
            if record is None or record.latitude is None or record.longitude is None:
                return None
            return Point(record.latitude, record.longitude)

        hospital_id = hospital.id if hospital else None
        try:
            source = location(hospital)
            destination = location(incident)
        except Unavailable:
            return IncidentPlan(incident.id, hospital_id, None, None, "invalid_coordinates")
        reason = None
        if not hospital:
            reason = "no_assignment"
        elif source is None or destination is None:
            reason = "missing_coordinates"
        return IncidentPlan(incident.id, hospital_id, source, destination, reason)
    finally:
        # Release the read transaction and pool connection before awaiting the network.
        db.rollback()


def user_plan(accident_id: int = Path(gt=0), user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    incident = db.query(Accident).join(Vehicle).filter(
        Accident.id == accident_id, Vehicle.user_id == user.id).first()
    if not incident:
        raise HTTPException(404, "Incident unavailable")
    hospital = None
    if incident.status.startswith("ambulance_dispatched"):
        assigned = db.query(Hospital).join(HospitalEmergencyAlert).filter(
            HospitalEmergencyAlert.accident_id == accident_id,
            HospitalEmergencyAlert.status == "DISPATCHED", Hospital.is_active.is_(True)).limit(2).all()
        if len(assigned) == 1:
            hospital = assigned[0]
    return resolve(db, incident, hospital)


def hospital_plan(accident_id: int = Path(gt=0), hospital: Hospital = Depends(get_current_hospital),
                  db: Session = Depends(get_db)):
    row = db.query(Accident, HospitalEmergencyAlert).join(HospitalEmergencyAlert).filter(
        Accident.id == accident_id, HospitalEmergencyAlert.hospital_id == hospital.id).first()
    if not row:
        raise HTTPException(404, "Incident unavailable")
    incident, alert = row
    if not alert_can_route(alert.status, incident.status):
        raise HTTPException(404, "Incident unavailable")
    return resolve(db, incident, hospital)


async def respond(plan, refresh):
    data = dict(accident_id=plan.accident_id, hospital_id=plan.hospital_id,
                source_kind="hospital", destination_kind="incident",
                source=asdict(plan.source) if plan.source else None,
                destination=asdict(plan.destination) if plan.destination else None,
                status="unavailable", reason=plan.reason, provider=None, geometry=None,
                distance_m=None, duration_s=None, calculated_at=None, age_seconds=None,
                fresh_for_seconds=FRESH_SECONDS, profile=roads.profile)
    if not plan.reason:
        try:
            data.update(await roads.plan(plan.source, plan.destination, refresh))
            data["status"] = "available"
        except Unavailable as exc:
            data["reason"] = str(exc)
    response = success_response(data, "Route calculated" if data["status"] == "available" else "Route unavailable")
    response.headers["Cache-Control"] = "private, no-store"
    return response


@router.get("/accidents/{accident_id}/route")
async def owner_route(plan: IncidentPlan = Depends(user_plan), refresh: bool = False):
    return await respond(plan, refresh)


@router.get("/hospitals/accidents/{accident_id}/route")
async def responder_route(plan: IncidentPlan = Depends(hospital_plan), refresh: bool = False):
    return await respond(plan, refresh)
