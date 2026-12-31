from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, List
from uuid import UUID

class CallParticipantResponse(BaseModel):
    id: int
    user_id: int
    full_name: str
    participant_role: str
    status: str
    invited_at: datetime
    accepted_at: Optional[datetime] = None
    joined_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class EmergencyCallSessionResponse(BaseModel):
    id: int
    accident_id: int
    victim_user_id: int
    livekit_room_name: str
    status: str
    winning_contact_user_id: Optional[int] = None
    invitation_started_at: Optional[datetime] = None
    revision: int = 1
    call_kind: str = "EMERGENCY"
    callback_target_id: Optional[int] = None
    attempt_number: Optional[int] = None
    expires_at_ms: Optional[int] = None
    server_time_ms: Optional[int] = None
    outcome: Optional[str] = None
    accepted_at: Optional[datetime] = None
    connected_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    created_at: datetime
    participants: List[CallParticipantResponse] = []

    class Config:
        from_attributes = True

class CallTokenResponse(BaseModel):
    token: str
    room_name: str
    participant_identity: str
    livekit_url: str

class CallAcceptResponse(BaseModel):
    session: EmergencyCallSessionResponse

class CallCallbackRequest(BaseModel):
    target_user_id: int = Field(gt=0)
    request_id: UUID


class CallActionRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=200)
