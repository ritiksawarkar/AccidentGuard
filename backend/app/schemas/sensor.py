from pydantic import BaseModel, Field, model_validator
from datetime import datetime
from typing import Optional

class SensorCreate(BaseModel):
    vehicle_id: int
    obstacle_distance: float = Field(ge=0, allow_inf_nan=False)
    acceleration_g: float = Field(ge=0, allow_inf_nan=False)
    gyroscope_rad_s: float = Field(ge=0, allow_inf_nan=False)


class VehicleTelemetryCreate(BaseModel):
    distance: float = Field(ge=0, allow_inf_nan=False)
    impact_g: float = Field(ge=0, allow_inf_nan=False)
    gyroscope_rad_s: float = Field(ge=0, allow_inf_nan=False)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    speed: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_coordinate_pair(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be provided together")
        if self.speed is not None and self.latitude is None:
            raise ValueError("Speed requires a GPS fix")
        return self

class SensorResponse(BaseModel):
    id: int
    vehicle_id: int
    obstacle_distance: float
    acceleration_g: float
    gyroscope_rad_s: float
    status: str
    timestamp: datetime

    class Config:
        from_attributes = True
