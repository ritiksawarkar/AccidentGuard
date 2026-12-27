from datetime import datetime, timedelta
from hashlib import sha256
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import EmergencyContact as Contact, User
from app.models.call import Pairing
from app.schemas.contact import ContactCreate, ContactUpdate, ContactResponse
from app.utils.response import success_response
from app.dependencies import get_current_user
from app.services.call_orchestration_service import remove_consent

router = APIRouter(prefix="/api/contacts", tags=["Emergency Contacts"])


def phone(value, strict=True):
    digits = re.sub(r"[ ()\-.]", "", value.strip())
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if re.fullmatch(r"[6-9][0-9]{9}", digits):
        digits = "+91" + digits
    if not digits.startswith("+") and digits.startswith("91") and len(digits) == 12:
        digits = "+" + digits
    if strict and not re.fullmatch(r"\+[1-9][0-9]{7,14}", digits):
        raise HTTPException(422, "Use a full international phone number")
    return digits


def locked_user(db, uid):
    return db.query(User).filter_by(id=uid).populate_existing().with_for_update().one()


def by_owner(db, uid, cid):
    locked_user(db, uid)
    row = db.query(Contact).filter_by(id=cid, user_id=uid).populate_existing().with_for_update().first()
    if row is None:
        raise HTTPException(404, "Contact not found")
    return row


def serialize(contact):
    return ContactResponse.model_validate(contact).model_dump()


@router.post("/pairing")
def pairing(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Display once. The contact shares this directly with the inviter out of band.
    code = secrets.token_hex(8)
    uid = current_user.id
    locked_user(db, uid)
    db.merge(Pairing(user_id=uid, digest=sha256(code.encode()).hexdigest(),
                     expires=datetime.utcnow() + timedelta(minutes=10)))
    db.commit()
    return success_response({"code": code}, "Share privately with the intended inviter")


def save(db, user, body, contact):
    uid = user.id
    creating = contact is None
    if creating:
        user = locked_user(db, uid)
        contact = Contact(user_id=uid, status="PENDING")
    number = phone(body.phone_number if body.phone_number is not None else contact.phone_number)
    if number == phone(user.phone_number, False):
        raise HTTPException(400, "Cannot add yourself")
    others = db.query(Contact).filter_by(user_id=uid).with_for_update().all()
    for other in others:
        if other.id == contact.id:
            continue
        if phone(other.phone_number, False) == number:
            raise HTTPException(409, "Duplicate contact")
        if body.is_primary:
            other.is_primary = False
    if creating or number != contact.phone_number or body.pairing_code:
        if contact.contact_user_id:
            remove_consent(db, uid, contact.contact_user_id)
        contact.contact_user_id, contact.paired_at, contact.status = None, None, "PENDING"
        contact.phone_number = number
        if body.pairing_code:
            digest = sha256(body.pairing_code.strip().lower().encode()).hexdigest()
            pairing = db.query(Pairing).filter_by(digest=digest).with_for_update().first()
            target = locked_user(db, pairing.user_id) if pairing else None
            if (not target or not target.is_active or target.id == uid or
                    pairing.expires <= datetime.utcnow() or phone(target.phone_number, False) != number):
                raise HTTPException(409, "Contact code invalid or expired")
            target.phone_number = number
            contact.contact_user_id = target.id
            contact.paired_at = datetime.utcnow()
            db.delete(pairing)
    for key in ("name", "relationship_type", "is_primary"):
        value = getattr(body, key)
        if value is not None:
            if isinstance(value, str) and (not value.strip() or len(value) > (100 if key == "name" else 50)):
                raise HTTPException(422, "Invalid contact field")
            setattr(contact, key, value)
    db.add(contact)
    db.commit()
    return success_response(serialize(contact), "Contact saved", 201 if creating else 200)


@router.post("")
def add_contact(contact_in: ContactCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return save(db, current_user, contact_in, None)


@router.get("")
def list_contacts(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return success_response([serialize(c) for c in db.query(Contact).filter_by(user_id=current_user.id)])


@router.put("/{contact_id}")
def update_contact(contact_id: int, contact_in: ContactUpdate, current_user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    return save(db, current_user, contact_in, by_owner(db, current_user.id, contact_id))


@router.delete("/{contact_id}")
def delete_contact(contact_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = by_owner(db, current_user.id, contact_id)
    remove_consent(db, current_user.id, row.contact_user_id)
    db.delete(row)
    db.commit()
    return success_response(message="Contact removed")


@router.get("/invitations/received")
def received(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Contact, User).join(User, User.id == Contact.user_id).filter(
        Contact.contact_user_id == current_user.id, Contact.paired_at.isnot(None),
        Contact.status.in_(("PENDING", "ACCEPTED")), User.is_active.is_(True)).all()
    return success_response([dict(serialize(c), inviter=u.full_name) for c, u in rows])


@router.post("/invitations/{invitation_id}/{action}")
def decide(invitation_id: int, action: str, current_user: User = Depends(get_current_user),
           db: Session = Depends(get_db)):
    uid = current_user.id
    if action == "cancel":
        row = by_owner(db, uid, invitation_id)
        if row.status != "PENDING":
            raise HTTPException(409, "Invitation closed")
        db.delete(row)
        db.commit()
        return success_response(message="Invitation cancelled")
    row = db.query(Contact).filter_by(id=invitation_id, contact_user_id=uid).with_for_update().first()
    if not row:
        raise HTTPException(404, "Invitation not found")
    desired = {"accept": "ACCEPTED", "reject": "REJECTED", "revoke": "REVOKED"}.get(action)
    if not desired:
        raise HTTPException(404, "Unknown decision")
    if row.status != desired:
        if action == "revoke" and row.status == "ACCEPTED":
            remove_consent(db, row.user_id, uid)
        elif (action == "revoke" or row.status != "PENDING" or not row.paired_at
              or row.phone_number != current_user.phone_number):
            raise HTTPException(409, "Invitation unavailable")
        row.status = desired
        db.commit()
    return success_response(serialize(row), "Decision saved")
