from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime

class ContactCreate(BaseModel):
    pairing_code: Optional[str] = Field(None, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    phone_number: str
    relationship_type: str = "Family"
    is_primary: bool = False

class ContactUpdate(BaseModel):
    pairing_code: Optional[str] = Field(None, max_length=64)
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    phone_number: Optional[str] = None
    relationship_type: Optional[str] = None
    is_primary: Optional[bool] = None

class ContactResponse(BaseModel):
    id: int
    user_id: int
    contact_user_id: Optional[int] = None
    name: str
    phone_number: str
    relationship_type: str
    is_primary: bool
    paired_at: Optional[datetime] = None
    inviter: Optional[str] = None
    status: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
