from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional

class GpsCreate(BaseModel):
    vehicle_id: int
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    speed: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)

class GpsResponse(BaseModel):
    id: int
    vehicle_id: int
    latitude: float
    longitude: float
    speed: Optional[float] = None
    timestamp: datetime

    class Config:
        from_attributes = True
