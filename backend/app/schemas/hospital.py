from pydantic import BaseModel, EmailStr, Field, ConfigDict, field_validator, model_validator
from typing import Optional, List
from datetime import datetime

class HospitalRegister(BaseModel):
    name: str
    email: EmailStr
    phone_number: str
    password: str
    address: str
    city: str = Field(min_length=1, pattern=r'\S')
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    total_ambulances: int = Field(ge=0, strict=True)
    available_ambulances: Optional[int] = Field(None, ge=0, strict=True)

    @model_validator(mode="after")
    def check_capacity(self):
        if self.available_ambulances is not None and self.available_ambulances > self.total_ambulances:
            raise ValueError("Availability exceeds total fleet")
        return self

class HospitalLogin(BaseModel):
    email: EmailStr
    password: str

class HospitalResponse(BaseModel):
    id: int
    name: str
    email: str
    phone_number: str
    address: str
    city: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    total_ambulances: Optional[int] = None
    available_ambulances: Optional[int] = None
    is_active: bool
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class AmbulanceDispatch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    ambulance_number: str = Field(min_length=1, max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9 -]*$")
    driver_name: str = Field(min_length=1, max_length=100)
    driver_phone: str = Field(pattern=r"^\+?[0-9][0-9 ()-]{5,25}[0-9]$")
    eta_minutes: Optional[int] = Field(None, gt=0, strict=True)
    notes: Optional[str] = Field(None, max_length=2000)

    @field_validator("driver_phone")
    @classmethod
    def validate_phone(cls, value):
        if not 7 <= sum(c.isdigit() for c in value) <= 15:
            raise ValueError("Enter a driver phone number with 7 to 15 digits")
        return value


class HospitalFleetUpdate(BaseModel):
    total_ambulances: Optional[int] = Field(None, ge=0, strict=True)
    available_ambulances: Optional[int] = Field(None, ge=0, strict=True)

class VictimInfo(BaseModel):
    user_name: Optional[str] = None
    user_phone: Optional[str] = None
    user_email: Optional[str] = None
    vehicle_name: Optional[str] = None
    vehicle_number: Optional[str] = None
    device_id: Optional[str] = None

class EmergencyAlertResponse(BaseModel):
    id: int
    hospital_id: int
    accident_id: int
    status: str
    damage_severity: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    impact_g: Optional[float] = None
    date_str: str
    time_str: str
    maps_url: Optional[str] = None
    victim: VictimInfo
    ambulance_number: Optional[str] = None
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    eta_minutes: Optional[int] = None
    notes: Optional[str] = None
    dispatched_at: Optional[datetime] = None
    admitted_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True
