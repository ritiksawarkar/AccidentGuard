
from app.services.ambulance_resource_guard import transfer_resource_is_busy

from app.services.ambulance_reservations import active_reservation
import os

from datetime import timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, EmailStr
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.database import get_db

from app.dependencies import (
    get_current_user,
    get_current_hospital,
)

from app.models import (
    User,
    Hospital,
    HospitalDriverMembership as Membership,
    AmbulanceDriverInvitation as Invitation,
    AmbulanceDriverAssignment as Assignment,
)

from app.models.ambulance import utc_now
from app.utils.response import success_response, error_response

router = APIRouter(tags=["Ambulance Drivers"])


class DriverInvite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr


def hospital_approved(hospital_id):
    allowed = {
        value.strip()
        for value in os.getenv(
            "AMBULANCE_VERIFIED_HOSPITAL_IDS", ""
        ).split(",")
    }

    return str(hospital_id) in allowed


def lock_hospital(db, hospital_id):
    return db.query(Hospital).filter_by(
        id=hospital_id,
        is_active=True,
    ).populate_existing().with_for_update().first()


def lock_user(db, user_id):
    return db.query(User).filter_by(
        id=user_id,
        is_active=True,
    ).populate_existing().with_for_update().first()


def membership_data(member):
    return {
        "id": member.id,
        "hospital_id": member.hospital_id,
        "user_id": member.user_id,
        "status": member.status,
        "duty_status": member.duty_status,
        "accepted_at": member.accepted_at,
        "revoked_at": member.revoked_at,
    }


def invitation_data(invitation, member, hospital):
    status = invitation.status

    if status == "PENDING" and invitation.expires_at <= utc_now():
        status = "EXPIRED"

    return {
        "id": invitation.id,
        "membership_id": member.id,
        "hospital_id": hospital.id,
        "hospital_name": hospital.name,
        "status": status,
        "expires_at": invitation.expires_at,
        "created_at": invitation.created_at,
        "responded_at": invitation.responded_at,
    }


@router.post("/api/hospitals/drivers/invite")
def invite_driver(
    body: DriverInvite,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    hospital = lock_hospital(db, hospital.id)

    if not hospital or not hospital_approved(hospital.id):
        db.rollback()
        return error_response(
            "HOSPITAL_NOT_VERIFIED",
            "Hospital driver authorization is not approved",
            403,
        )

    user = db.query(User).filter_by(
        email=str(body.email).lower(),
        is_active=True,
    ).with_for_update().first()

    if not user:
        db.rollback()
        return error_response(
            "USER_NOT_FOUND",
            "Eligible registered user not found",
            404,
        )

    member = db.query(Membership).filter_by(
        hospital_id=hospital.id,
        user_id=user.id,
    ).with_for_update().first()

    if member and member.status == "ACCEPTED":
        db.rollback()
        return error_response(
            "ALREADY_AUTHORIZED",
            "User is already an authorized driver",
            409,
        )

    now = utc_now()

    try:

        if not member:
            member = Membership(
                hospital_id=hospital.id,
                user_id=user.id,
                status="PENDING",
                duty_status="OFF_DUTY",
            )

            db.add(member)
            db.flush()

        pending = db.query(Invitation).filter_by(
            membership_id=member.id,
            status="PENDING",
        ).with_for_update().all()

        for invitation in pending:

            if invitation.expires_at > now:
                db.rollback()
                return error_response(
                    "INVITATION_PENDING",
                    "An active invitation already exists",
                    409,
                )

            invitation.status = "EXPIRED"

        member.status = "PENDING"
        member.duty_status = "OFF_DUTY"
        member.accepted_at = None
        member.revoked_at = None

        invitation = Invitation(
            membership_id=member.id,
            status="PENDING",
            expires_at=now + timedelta(hours=24),
        )

        db.add(invitation)
        db.commit()
        db.refresh(invitation)

        return success_response(
            invitation_data(invitation, member, hospital),
            "Driver invitation created",
            201,
        )

    except IntegrityError:

        db.rollback()

        return error_response(
            "INVITATION_CONFLICT",
            "Invitation could not be created",
            409,
        )


@router.get("/api/hospitals/drivers")
def list_hospital_drivers(
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    rows = db.query(Membership, User).join(
        User,
        User.id == Membership.user_id,
    ).filter(
        Membership.hospital_id == hospital.id
    ).order_by(Membership.id).all()

    result = []

    for member, user in rows:
        result.append({
            **membership_data(member),
            "full_name": user.full_name,
            "user_active": bool(user.is_active),
        })

    return success_response(result)


@router.get("/api/users/driver/invitations")
def list_user_invitations(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    rows = db.query(
        Invitation, Membership, Hospital
    ).join(
        Membership,
        Membership.id == Invitation.membership_id,
    ).join(
        Hospital,
        Hospital.id == Membership.hospital_id,
    ).filter(
        Membership.user_id == user.id
    ).order_by(Invitation.id.desc()).all()

    return success_response([
        invitation_data(invitation, member, hospital)
        for invitation, member, hospital in rows
    ])


def respond_to_invitation(db, user, invitation_id, accept):

    reference = db.query(Invitation, Membership).join(
        Membership,
        Membership.id == Invitation.membership_id,
    ).filter(
        Invitation.id == invitation_id,
        Membership.user_id == user.id,
    ).first()

    if not reference:
        return error_response(
            "NOT_FOUND", "Invitation not found", 404
        )

    member_id = reference[1].id
    hospital_id = reference[1].hospital_id

    hospital = lock_hospital(db, hospital_id)

    if not hospital:
        db.rollback()
        return error_response(
            "HOSPITAL_INACTIVE", "Hospital unavailable", 409
        )

    if not lock_user(db, user.id):
        db.rollback()
        return error_response(
            "USER_INACTIVE", "User unavailable", 403
        )

    member = db.query(Membership).filter_by(
        id=member_id,
        hospital_id=hospital_id,
        user_id=user.id,
    ).populate_existing().with_for_update().first()

    invitation = db.query(Invitation).filter_by(
        id=invitation_id,
        membership_id=member_id,
    ).populate_existing().with_for_update().first()

    if not member or not invitation:
        db.rollback()
        return error_response(
            "NOT_FOUND", "Invitation not found", 404
        )

    now = utc_now()
    target = "ACCEPTED" if accept else "REJECTED"

    if invitation.status == target and member.status == target:
        return success_response(
            membership_data(member),
            "Response already recorded",
        )

    if invitation.status != "PENDING" or member.status != "PENDING":
        db.rollback()
        return error_response(
            "INVALID_STATE",
            "Invitation is no longer pending",
            409,
        )

    if invitation.expires_at <= now:
        invitation.status = "EXPIRED"
        db.commit()

        return error_response(
            "INVITATION_EXPIRED",
            "Invitation has expired",
            409,
        )

    if accept and not hospital_approved(hospital_id):
        db.rollback()
        return error_response(
            "HOSPITAL_NOT_VERIFIED",
            "Hospital authorization is unavailable",
            403,
        )

    invitation.status = target
    invitation.responded_at = now

    member.status = target
    member.duty_status = "OFF_DUTY"
    member.accepted_at = now if accept else None

    db.commit()
    db.refresh(member)

    return success_response(
        membership_data(member),
        "Invitation accepted" if accept else "Invitation rejected",
    )


@router.post("/api/users/driver/invitations/{invitation_id}/accept")
def accept_invitation(
    invitation_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return respond_to_invitation(db, user, invitation_id, True)


@router.post("/api/users/driver/invitations/{invitation_id}/reject")
def reject_invitation(
    invitation_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return respond_to_invitation(db, user, invitation_id, False)


@router.get("/api/users/driver/memberships")
def list_user_memberships(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):

    rows = db.query(Membership, Hospital).join(
        Hospital,
        Hospital.id == Membership.hospital_id,
    ).filter(
        Membership.user_id == user.id
    ).all()

    return success_response([
        {
            **membership_data(member),
            "hospital_name": hospital.name,
            "driver_authorized": (
                member.status == "ACCEPTED"
                and bool(hospital.is_active)
                and hospital_approved(hospital.id)
            ),
        }
        for member, hospital in rows
    ])


@router.post("/api/hospitals/drivers/{membership_id}/revoke")
def revoke_driver(
    membership_id: int,
    hospital: Hospital = Depends(get_current_hospital),
    db: Session = Depends(get_db),
):

    if not lock_hospital(db, hospital.id):
        db.rollback()
        return error_response(
            "HOSPITAL_INACTIVE", "Hospital unavailable", 403
        )

    member = db.query(Membership).filter_by(
        id=membership_id,
        hospital_id=hospital.id,
    ).populate_existing().with_for_update().first()

    if not member:
        db.rollback()
        return error_response(
            "NOT_FOUND", "Driver membership not found", 404
        )

    assigned = db.query(Assignment).filter_by(
        hospital_id=hospital.id,
        driver_user_id=member.user_id,
    ).with_for_update().first()

    if (
        assigned
        or member.duty_status == "ON_DUTY"
        or (active_reservation(db, driver_user_id=member.user_id) or transfer_resource_is_busy(db, driver_user_id=member.user_id))
    ):
        db.rollback()
        return error_response(
            "DRIVER_ASSIGNED",
            "Resolve current duty and assignment before revocation",
            409,
        )

    if member.status == "REVOKED":
        return success_response(
            membership_data(member),
            "Membership already revoked",
        )

    member.status = "REVOKED"
    member.duty_status = "OFF_DUTY"
    member.revoked_at = utc_now()

    pending = db.query(Invitation).filter_by(
        membership_id=member.id,
        status="PENDING",
    ).with_for_update().all()

    for invitation in pending:
        invitation.status = "CANCELLED"
        invitation.responded_at = utc_now()

    db.commit()
    db.refresh(member)

    return success_response(
        membership_data(member),
        "Driver authorization revoked",
    )
