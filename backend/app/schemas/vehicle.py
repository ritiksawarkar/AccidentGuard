from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime

class VehicleCreate(BaseModel):
    name: str
    vehicle_number: str
    device_id: Optional[str] = None

class VehicleUpdate(BaseModel):
    name: Optional[str] = None
    vehicle_number: Optional[str] = None
    device_id: Optional[str] = None
    status: Optional[str] = None
    battery_level: Optional[int] = Field(None, ge=0, le=100)

class VehicleResponse(BaseModel):
    id: int
    user_id: int
    name: str
    vehicle_number: str
    device_id: Optional[str]
    status: str
    battery_level: Optional[int] = None
    is_active: bool
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True
