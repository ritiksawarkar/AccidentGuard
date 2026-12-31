from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text, UniqueConstraint, Index
from sqlalchemy.orm import relationship
from datetime import datetime
from app.database import Base

class EmergencyCallSession(Base):
    __tablename__ = "emergency_call_sessions"
    __table_args__ = (UniqueConstraint("accident_id", "workflow_slot", name="uq_call_accident_workflow"),
                      Index("ix_call_callback_rate", "victim_user_id", "callback_target_id", "created_at"),
                      Index("ix_call_retry_scan", "workflow_slot", "ended_at"))

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    accident_id = Column(Integer, ForeignKey("accidents.id", ondelete="CASCADE"), nullable=False, index=True)
    workflow_slot = Column(String(80), nullable=False, default="emergency:1", server_default="emergency:1")
    callback_target_id = Column(Integer, nullable=True)
    callback_origin_id = Column(Integer, nullable=True)
    retry_seen_at = Column(DateTime, nullable=True)
    retry_stopped_at = Column(DateTime, nullable=True)
    victim_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    livekit_room_name = Column(String(100), nullable=False, unique=True)
    status = Column(String(50), nullable=False, default="CREATED") # CREATED, INITIATING, RINGING, CONNECTED, ENDED, CANCELLED, FAILED
    winning_contact_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    
    invitation_started_at = Column(DateTime, nullable=True)
    accepted_at = Column(DateTime, nullable=True)
    last_media_at = Column(DateTime, nullable=True)
    probe_after = Column(DateTime, nullable=True)
    victim_login = Column(String(64), nullable=True)
    winner_login = Column(String(64), nullable=True)
    revision = Column(Integer, nullable=False, default=1)
    connected_at = Column(DateTime, nullable=True)
    ended_at = Column(DateTime, nullable=True)
    
    cancellation_reason = Column(String(255), nullable=True)
    failure_reason = Column(Text, nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    accident = relationship("Accident")
    victim = relationship("User", foreign_keys=[victim_user_id])
    winner = relationship("User", foreign_keys=[winning_contact_user_id])
    participants = relationship("CallParticipant", back_populates="session", cascade="all, delete-orphan")

class CallParticipant(Base):
    __tablename__ = "call_participants"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    session_id = Column(Integer, ForeignKey("emergency_call_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    participant_role = Column(String(50), nullable=False) # victim, responder
    status = Column(String(50), nullable=False, default="PENDING") # PENDING, RINGING, ACCEPTED, REJECTED, MISSED, CONNECTED, DISCONNECTED, ALREADY_CONNECTED, FAILED
    
    invited_at = Column(DateTime, default=datetime.utcnow)
    accepted_at = Column(DateTime, nullable=True)
    joined_at = Column(DateTime, nullable=True)
    left_at = Column(DateTime, nullable=True)
    
    rejection_reason = Column(String(255), nullable=True)
    failure_reason = Column(Text, nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    session = relationship("EmergencyCallSession", back_populates="participants")
    user = relationship("User")

    @property
    def full_name(self):
        return self.user.full_name if self.user else ""

# New tables have no external side effects. Rows are written with their owning transition.
class CallDevice(Base):
    __tablename__ = "call_devices"
    installation = Column(String(64), primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)
    login = Column(String(64), nullable=False, index=True)
    token_digest = Column(String(64), nullable=False, unique=True)
    token = Column(String(2048), nullable=False)
    expires = Column(DateTime, nullable=False)


class RevokedLogin(Base):
    __tablename__ = "call_revocations"
    login = Column(String(64), primary_key=True)
    expires = Column(DateTime, nullable=False, index=True)


class Pairing(Base):
    __tablename__ = "contact_pairings"
    user_id = Column(Integer, primary_key=True)
    digest = Column(String(64), nullable=False, unique=True)
    expires = Column(DateTime, nullable=False)


class CallWork(Base):
    __tablename__ = "call_work"
    id = Column(Integer, primary_key=True, autoincrement=True)
    dedup = Column(String(160), nullable=False, unique=True)
    session_id = Column(Integer, nullable=False, index=True)
    event = Column(String(48), nullable=False)
    user_id = Column(Integer, nullable=True)
    installation = Column(String(64), nullable=True)
    login = Column(String(64), nullable=True)
    notification_id = Column(Integer, nullable=True)
    revision = Column(Integer, nullable=False)
    due = Column(DateTime, nullable=False, index=True)
    expires = Column(DateTime, nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    state = Column(String(20), nullable=False, default="queued")
    lease = Column(String(32), nullable=True)
    completed_at = Column(DateTime, nullable=True)

class CallHistoryRead(Base):
    __tablename__ = "call_history_reads"
    participant_id = Column(Integer, ForeignKey("call_participants.id", ondelete="CASCADE"), primary_key=True)
    read_at = Column(DateTime, nullable=False, default=datetime.utcnow)
