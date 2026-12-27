from pydantic import BaseModel, Field, model_validator
from datetime import datetime
from typing import Optional

class AccidentCreate(BaseModel):
    vehicle_id: int = Field(gt=0, strict=True)
    request_id: Optional[str] = Field(None, pattern=r"^[a-f0-9-]{32,36}$")
    location_source: Optional[str] = Field(None, pattern="^(phone|vehicle)$")
    latitude: Optional[float] = Field(default=None, strict=True, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, strict=True, ge=-180, le=180)
    impact_g: Optional[float] = Field(default=None, strict=True, ge=0, le=10000, allow_inf_nan=False)
    date_str: Optional[str] = Field(None, max_length=30)
    time_str: Optional[str] = Field(None, max_length=30)

    @model_validator(mode="after")
    def validate_coordinate_pair(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be provided together")
        if self.location_source and self.latitude is None:
            raise ValueError("A GPS source requires coordinates")
        return self

class AccidentResponse(BaseModel):
    id: int
    vehicle_id: int
    date_str: str
    time_str: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    impact_g: Optional[float] = None
    status: str
    timestamp: Optional[datetime] = None
    request_id: Optional[str] = None
    location_source: Optional[str] = None
    response_hospital: Optional[str] = None
    response_hospital_id: Optional[int] = None
    hospital_latitude: Optional[float] = None
    hospital_longitude: Optional[float] = None
    ambulance_number: Optional[str] = None
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    eta_minutes: Optional[int] = None
    dispatched_at: Optional[datetime] = None
    admitted_at: Optional[datetime] = None
    call_session_id: Optional[int] = None
    call_status: Optional[str] = None
    call_outcome: Optional[str] = None

    class Config:
        from_attributes = True
