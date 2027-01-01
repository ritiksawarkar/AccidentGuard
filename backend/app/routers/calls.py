from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Response
from app.schemas.call import HistorySearch
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models import User, Accident
from app.services import call_retry_service as retries
from app.models.call import EmergencyCallSession as Call, CallParticipant as Member
from app.schemas.call import EmergencyCallSessionResponse, CallActionRequest, CallTokenResponse, CallCallbackRequest
from app.services.call_orchestration_service import (
    ACTIVE, CallOrchestrationService, close, deadline, eligible, expire, lock, call_consent, callback_allowed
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
    if call.status in ACTIVE and not callback_allowed(db, call):
        raise HTTPException(409, "Consent unavailable")
    if call.status in ACTIVE and not authorized(call, user):
        if (call.status != "RINGING" or member.status != "RINGING"
                or not call_consent(db, call, user.id)):
            raise HTTPException(409, "Invitation closed")
    if (retries.enabled() and call.status in ACTIVE and call.retry_seen_at is not None
            and call.victim_user_id == user.id and authorized(call, user)):
        call = lock(db, sid)
        if retries.record_activity(call, user.id, getattr(user, "login_id", None)):
            db.commit()
    return call


def render(db, call, uid):
    # Do not expose other invitees, contact information or room credentials.
    fields = {field: getattr(call, field) for field in (
        "id", "accident_id", "victim_user_id", "livekit_room_name", "status", "revision",
        "winning_contact_user_id", "invitation_started_at", "accepted_at", "connected_at",
        "ended_at", "created_at")}
    fields["participants"] = db.query(Member).options(joinedload(Member.user)).filter(Member.session_id == call.id,
        Member.user_id.in_([call.victim_user_id, uid, (call.winning_contact_user_id or call.callback_target_id) if uid == call.victim_user_id else None])).all()
    return EmergencyCallSessionResponse.model_validate(dict(fields, outcome=call.failure_reason,
        call_kind="CALLBACK" if call.callback_target_id is not None else "EMERGENCY", callback_target_id=call.callback_target_id,
        attempt_number=retries.attempt_number(call),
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


@router.get("/history")
def get_emergency_history(before_id: int = 0, missed_only: bool = False, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services import call_history_service as history
    return history.page(db, current_user.id, eligible, before_id, missed_only)


@router.post("/history/search")
def search_history(filters: HistorySearch, response: Response, current_user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    from app.services.call_history_search import search
    response.headers["Cache-Control"] = "private, no-store"
    return search(db, current_user.id, filters)


@router.get("/unread-count")
def get_emergency_unread_count(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services import call_history_service as history
    return {"count": history.unread_count(db, current_user.id)}


@router.get("/history/{session_id}")
def get_emergency_history_detail(session_id: int, response: Response, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services import call_history_service as history
    entry = history.detail(db, current_user.id, session_id, eligible)
    if entry is None:
        raise HTTPException(404, "History not found")
    from app.services.call_history_search import enrich_detail
    response.headers["Cache-Control"] = "private, no-store"
    return enrich_detail(db, current_user.id, entry)


@router.post("/{session_id}/callback", response_model=EmergencyCallSessionResponse)
def callback_call(session_id: int, action: CallCallbackRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services import call_callback_service as callback
    if not callback.enabled():
        raise HTTPException(503, "Callback not enabled")
    uid, login = current_user.id, current_user.login_id
    try:
        call = callback.start(db, uid, login, session_id, action.target_user_id, action.request_id)
    except callback.CallbackError as exc:
        db.rollback()
        raise HTTPException(exc.status, str(exc), headers={"Retry-After": "60"} if exc.status == 429 else None) from None
    return render(db, call, uid)


@router.get("/history/{session_id}/accident")
def get_emergency_history_accident(session_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services import call_history_service as history
    summary = history.accident_summary(db, current_user.id, session_id, eligible)
    if summary is None:
        raise HTTPException(404, "Accident summary not available")
    return summary


@router.patch("/history/{session_id}/read")
def mark_emergency_history_read(session_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services import call_history_service as history
    if not history.mark_read(db, current_user.id, session_id):
        raise HTTPException(404, "History not found")
    return {"read": True}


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
    if not callback_allowed(db, call) or (uid != call.victim_user_id and not call_consent(db, call, uid)):
        raise HTTPException(403, "Consent unavailable")
    try:
        token = livekit_service.generate_token(call.livekit_room_name, str(uid))
    except Exception:
        raise HTTPException(503, "Audio service unavailable") from None
    if retries.record_activity(call, uid, current_user.login_id, issued=True):
        db.commit()
    return dict(token=token, room_name=call.livekit_room_name, participant_identity=str(uid),
                livekit_url=settings.LIVEKIT_URL)


@router.post("/{session_id}/end")
def end_call(session_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Serialize explicit workflow stop with automatic retry creation.
    uid, login = current_user.id, current_user.login_id
    snapshot = db.query(Call.accident_id).filter_by(id=session_id).first()
    if not snapshot:
        raise HTTPException(404, "Call not found")
    db.rollback()
    db.query(Accident).filter_by(id=snapshot[0]).populate_existing().with_for_update().first()
    call = lock(db, session_id)
    if not call:
        raise HTTPException(404, "Call not found")
    if not ((call.victim_user_id == uid and call.victim_login in (None, login)) or
            (call.winning_contact_user_id == uid and call.winner_login in (None, login))):
        raise HTTPException(403, "Cannot end call")
    expire(db, call)
    changed = close(db, call, "ENDED", "Ended by participant")
    if call.victim_user_id == uid:
        retries.stop_workflow(db, call, uid)
    status = call.status
    db.commit()
    return success_response({"session_id": session_id, "status": status, "already_ended": not changed},
                            "Call closed. Provider cleanup is processed separately.")
