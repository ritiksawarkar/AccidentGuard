from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models import User
from app.models.call import EmergencyCallSession as Call, CallParticipant as Member
from app.schemas.call import EmergencyCallSessionResponse, CallActionRequest, CallTokenResponse
from app.services.call_orchestration_service import (
    ACTIVE, CallOrchestrationService, close, deadline, eligible, expire, lock
)
from app.services.livekit_service import livekit_service
from app.utils.response import success_response, error_response

router = APIRouter(prefix="/api/calls", tags=["Emergency Calls"])


def millis(value):
    return int(value.replace(tzinfo=timezone.utc).timestamp() * 1000)


def authorized(call, user):
    if call.victim_user_id == user.id:
        return call.victim_login in (None, getattr(user, "login_id", None))
    return (call.winning_contact_user_id == user.id and
            call.winner_login in (None, getattr(user, "login_id", None)))


def read(db, sid, user):
    call = db.get(Call, sid, populate_existing=True)
    if not call:
        raise HTTPException(404, "Call not found")
    member = db.query(Member).filter_by(session_id=sid, user_id=user.id).first()
    if not member:
        raise HTTPException(403, "Not a participant")
    if call.status == "RINGING" and datetime.utcnow() >= deadline(call):
        call = lock(db, sid)
        expire(db, call)
        db.commit()
    if call.status in ACTIVE and not authorized(call, user):
        if (call.status != "RINGING" or member.status != "RINGING"
                or not eligible(db, call.victim_user_id, user.id)):
            raise HTTPException(409, "Invitation closed")
    return call


def render(db, call, uid):
    # Do not expose other invitees, contact information or room credentials.
    fields = {field: getattr(call, field) for field in (
        "id", "accident_id", "victim_user_id", "livekit_room_name", "status", "revision",
        "winning_contact_user_id", "invitation_started_at", "accepted_at", "connected_at",
        "ended_at", "created_at")}
    fields["participants"] = db.query(Member).options(joinedload(Member.user)).filter(Member.session_id == call.id,
        Member.user_id.in_([call.victim_user_id, uid, call.winning_contact_user_id if uid == call.victim_user_id else None])).all()
    return EmergencyCallSessionResponse.model_validate(dict(fields, outcome=call.failure_reason,
        expires_at_ms=millis(deadline(call)) if call.status == "RINGING" else None,
        server_time_ms=millis(datetime.utcnow())))


@router.get("/active", response_model=List[EmergencyCallSessionResponse])
def get_active_calls(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ids = db.query(Call.id).join(Member).filter(Member.user_id == current_user.id,
        Call.status.in_(ACTIVE), Member.status.in_(("RINGING", "PENDING", "CONNECTED", "ACCEPTED"))
    ).order_by(Call.id.desc()).all()
    results = []
    for sid, in ids:
        try:
            call = read(db, sid, current_user)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            continue
        if call.status in ACTIVE:
            results.append(render(db, call, current_user.id))
    return results


@router.get("/{session_id}", response_model=EmergencyCallSessionResponse)
def get_call_details(session_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return render(db, read(db, session_id, current_user), current_user.id)


@router.post("/{session_id}/accept")
def accept_call(session_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    uid, login = current_user.id, current_user.login_id
    try:
        call = CallOrchestrationService.accept_call(db, session_id, uid, login)
    except ValueError:
        db.rollback()
        return error_response("CONFLICT", "Invitation closed or another responder selected", 409)
    if not call:
        raise HTTPException(404, "Call not found")
    # Acceptance is durable independently of LiveKit availability. Join via /token.
    call = read(db, session_id, current_user)
    if call.status not in ACTIVE or not authorized(call, current_user):
        raise HTTPException(409, "Call ended")
    return success_response({"session": render(db, call, uid)}, "Responder selected")


@router.post("/{session_id}/reject")
def reject_call(session_id: int, action: CallActionRequest, current_user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    result = CallOrchestrationService.reject_call(db, session_id, current_user.id, "Declined")
    if result != "OK":
        raise HTTPException({"FORBIDDEN": 403, "NOT_FOUND": 404}.get(result, 409), "Invitation unavailable")
    return success_response(message="Invitation declined")


@router.post("/{session_id}/token", response_model=CallTokenResponse)
def get_call_token(session_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = current_user.id
    call = lock(db, session_id)
    if not call:
        raise HTTPException(404, "Call not found")
    if not authorized(call, current_user):
        raise HTTPException(403, "Cannot join call")
    if expire(db, call) or call.status not in ACTIVE:
        db.commit()
        raise HTTPException(409, "Call closed")
    if uid != call.victim_user_id and not eligible(db, call.victim_user_id, uid):
        raise HTTPException(403, "Consent unavailable")
    try:
        token = livekit_service.generate_token(call.livekit_room_name, str(uid))
    except Exception:
        raise HTTPException(503, "Audio service unavailable") from None
    return dict(token=token, room_name=call.livekit_room_name, participant_identity=str(uid),
                livekit_url=settings.LIVEKIT_URL)


@router.post("/{session_id}/end")
def end_call(session_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    call = lock(db, session_id)
    if not call:
        raise HTTPException(404, "Call not found")
    if not authorized(call, current_user):
        raise HTTPException(403, "Cannot end call")
    expire(db, call)
    changed = close(db, call, "ENDED", "Ended by participant")
    status = call.status
    db.commit()
    return success_response({"session_id": session_id, "status": status, "already_ended": not changed},
                            "Call closed. Provider cleanup is processed separately.")
