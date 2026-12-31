"""Durable leased delivery and authoritative room reconciliation, without network I/O under row locks."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import or_
from app.models import User, Notification, Accident
from app.models.call import CallWork as Work, CallDevice as Device, CallParticipant as Member, EmergencyCallSession as Call
from app.services.call_orchestration_service import ACTIVE, decline, eligible, lock, expire, close, deadline, call_consent, callback_allowed
from app.services import call_retry_service as retries
from app.services.notification_service import NotificationService
from app.services.livekit_service import livekit_service

log = logging.getLogger(__name__)


def claim(factory):
    now = datetime.utcnow()
    with factory() as db:
        rows = db.query(Work).filter(Work.state.in_(("queued", "leased")), Work.due <= now
            ).order_by(Work.due, Work.id).limit(32).with_for_update().all()
        leases = []
        for row in rows:
            row.lease = uuid4().hex
            row.state = "leased"
            row.due = now + timedelta(seconds=45)
            row.attempts += 1
            leases.append((row.id, row.lease))
        db.commit()
        return leases


def prepare(factory, key):
    with factory() as db:
        row = db.get(Work, key[0])
        if not row or row.lease != key[1] or row.state != "leased":
            return None
        call = db.get(Call, row.session_id)
        now = datetime.utcnow()
        if not call or row.expires <= now:
            return None
        if row.event == "CLOSE_ROOM":
            if call.status in ACTIVE:
                return None
            ids = [uid for uid in (call.victim_user_id, call.winning_contact_user_id) if uid]
            return ("close", call.livekit_room_name, ids)
        device = db.get(Device, row.installation)
        if (not device or device.login != row.login or device.user_id != row.user_id or
                device.expires <= now or not db.get(User, row.user_id).is_active):
            return None
        if row.event == "INVITATION":
            member = db.query(Member).filter_by(session_id=call.id, user_id=row.user_id).first()
            if (call.status != "RINGING" or not member or member.status != "RINGING"
                    or now >= deadline(call) or not call_consent(db, call, row.user_id)):
                return None
        if row.event == "RETRY_READY" and (call.status != "RINGING" or now >= deadline(call)
                or row.user_id != call.victim_user_id or row.login != call.victim_login
                or row.revision != call.revision):
            return None
        if row.event in ("ACCEPTED", "TAKEN") and call.revision != row.revision:
            return None
        if row.event in ("ACCIDENT", "ACCIDENT_CANCELLED"):
            if row.event == "ACCIDENT" and db.get(Accident, call.accident_id).status == "cancelled":
                return None
            if row.user_id != call.victim_user_id and not eligible(db, call.victim_user_id, row.user_id):
                return None
        payload = {"type": "EMERGENCY_CALL_" + row.event, "session_id": str(call.id),
                   "recipient_id": str(row.user_id), "revision": str(row.revision),
                   "expires_at_ms": str(int(row.expires.replace(tzinfo=timezone.utc).timestamp()*1000))}
        return ("push", device.token, payload, max(0, int((row.expires - now).total_seconds())))


def finish(factory, key, result, sent_token=None):
    with factory() as db:
        row = db.query(Work).filter_by(id=key[0], lease=key[1], state="leased").with_for_update().first()
        if not row:
            return
        now = datetime.utcnow()
        if result == "invalid":
            db.query(Device).filter_by(installation=row.installation, login=row.login, token=sent_token).delete()
        if result == "retry" and row.attempts < (10 if row.event == "CLOSE_ROOM" else 5):
            row.due = now + timedelta(seconds=min(120, 2 ** row.attempts))
            if row.due < row.expires:
                row.state = "queued"
                db.commit()
                return
        row.completed_at = now
        row.state = "failed" if result in ("retry", "invalid") else result
        if row.state == "failed":
            row.due = now + timedelta(seconds=30)
            log.warning("Call work %d exhausted after %d attempts", row.id, row.attempts)
        if row.notification_id:
            notice = db.query(Notification).filter_by(id=row.notification_id).with_for_update().first()
            if notice and notice.status != "provider_accepted":
                if result == "accepted":
                    notice.status, notice.sent_at = "provider_accepted", now
                else:
                    notice.status = row.state
        if row.event == "INVITATION" and row.state == "failed":
            call = lock(db, row.session_id)
            db.flush()
            remaining = db.query(Work).filter_by(session_id=row.session_id, user_id=row.user_id,
                event="INVITATION").filter(Work.state.in_(("leased", "queued", "accepted"))).count()
            if not remaining and call and call.status == "RINGING":
                decline(db, call, row.user_id, "Delivery unavailable", "UNREACHABLE")
        db.commit()


async def deliver(factory, key, semaphore):
    async with semaphore:
        args = await asyncio.to_thread(prepare, factory, key)
        result = "skipped"
        try:
            if args and args[0] == "close":
                await asyncio.wait_for(livekit_service.close(*args[1:]), timeout=12)
                result = "closed"
            elif args:
                result = await asyncio.wait_for(asyncio.to_thread(NotificationService.send, *args[1:]), timeout=8)
        except Exception:
            result = "retry"
        await asyncio.to_thread(finish, factory, key, result, args[1] if args and args[0] == "push" else None)


def due_calls(factory):
    now = datetime.utcnow()
    with factory() as db:
        rows = db.query(Call).filter(or_(
            (Call.status == "RINGING") & (or_(Call.invitation_started_at.is_(None),
                Call.invitation_started_at <= now - timedelta(seconds=35))),
            (Call.status.in_(("CONNECTING", "CONNECTED"))) &
                or_(Call.probe_after.is_(None), Call.probe_after <= now),
            Call.status.in_(("CREATED", "INITIATING"))
        )).order_by(Call.id).limit(40).with_for_update().all()
        probes = []
        for call in rows:
            if call.status in ("CREATED", "INITIATING"):
                close(db, call, "FAILED", "Incomplete legacy call")
            elif not callback_allowed(db, call):
                close(db, call, "ENDED", "Contact consent withdrawn")
            elif not expire(db, call) and call.status in ("CONNECTING", "CONNECTED"):
                call.probe_after = now.replace(microsecond=0) + timedelta(seconds=10)
                probes.append((call.id, call.livekit_room_name, call.probe_after))
        db.commit()
        return probes


def observe(factory, sid, lease, present):
    with factory() as db:
        call = lock(db, sid)
        if (not call or call.status not in ("CONNECTING", "CONNECTED") or call.probe_after != lease
                or lease is None or datetime.utcnow() >= lease):
            return
        now = datetime.utcnow()
        # Consume this observation once. The next claim assigns a new lease.
        call.probe_after = lease + timedelta(seconds=1)
        expected = {str(call.victim_user_id), str(call.winning_contact_user_id)}
        if not callback_allowed(db, call):
            close(db, call, "ENDED", "Contact consent withdrawn")
        elif present - expected:
            close(db, call, "FAILED", "Unexpected room membership")
        elif not expire(db, call):
            for p in db.query(Member).filter_by(session_id=sid):
                if str(p.user_id) in present:
                    p.joined_at = p.joined_at or now
                    p.status, p.left_at = "CONNECTED", None
                elif p.status == "CONNECTED" and not p.left_at:
                    p.left_at = now
            if present == expected:
                call.connected_at = call.connected_at or now
                call.last_media_at = now
                call.status = "CONNECTED"
            elif call.last_media_at and now - call.last_media_at >= timedelta(seconds=75):
                close(db, call, "ENDED", "Participant absent beyond recovery window")
        db.commit()


async def probe(factory, info, semaphore):
    sid, room, lease = info
    async with semaphore:
        try:
            present = await asyncio.wait_for(livekit_service.participants(room), 6)
        except Exception:
            log.warning("Room state unavailable for call %d", sid)
            return
        await asyncio.to_thread(observe, factory, sid, lease, present)


async def tick(factory):
    semaphore = asyncio.Semaphore(10)
    probes = await asyncio.to_thread(due_calls, factory)
    retry_count = await asyncio.to_thread(retries.tick, factory)
    leases = await asyncio.to_thread(claim, factory)
    results = await asyncio.gather(*(deliver(factory, key, semaphore) for key in leases),
                                   *(probe(factory, info, semaphore) for info in probes), return_exceptions=True)
    if any(isinstance(r, Exception) for r in results):
        raise RuntimeError("Deferred emergency work failed")
    return len(leases) + len(probes) + retry_count


async def run(factory):
    while True:
        try:
            count = await tick(factory)
            await asyncio.sleep(0.25 if count else 2)
        except Exception:
            log.error("Emergency worker unavailable. Retrying after backoff.")
            await asyncio.sleep(5)
