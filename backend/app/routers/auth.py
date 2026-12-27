from hashlib import sha256
from datetime import datetime
from sqlalchemy import or_
from app.models.call import CallDevice, RevokedLogin, Pairing, EmergencyCallSession as Call
from app.models.contact import EmergencyContact
from app.routers.contacts import locked_user, phone
from app.services.call_orchestration_service import ACTIVE, close, remove_consent
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.database import get_db
from app.models import User
from app.schemas.auth import UserRegister, UserLogin, UserResponse, TokenResponse, FCMTokenUpdate
from app.utils.security import hash_password, verify_password, create_access_token
from app.utils.response import success_response, error_response
from app.dependencies import get_current_user

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

@router.post("/register")
def register_user(user_in: UserRegister, db: Session = Depends(get_db)):
    # Check for existing user before attempting insertion
    existing = db.query(User).filter(User.email == user_in.email).first()
    if existing:
        return error_response("EMAIL_EXISTS", "User with this email already exists", status_code=status.HTTP_400_BAD_REQUEST)
    
    try:
        new_user = User(
            full_name=user_in.full_name,
            email=user_in.email,
            phone_number=phone(user_in.phone_number, False),
            password_hash=hash_password(user_in.password),
            is_active=True
        )
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        
        user_data = UserResponse.model_validate(new_user).model_dump()
        return success_response(data=user_data, message="Registration successful", status_code=status.HTTP_201_CREATED)
    except IntegrityError:
        db.rollback()
        return error_response("EMAIL_EXISTS", "A user with this email already exists.", status_code=status.HTTP_400_BAD_REQUEST)
    except Exception:
        db.rollback()
        return error_response("SERVER_ERROR", "An unexpected error occurred during registration.", status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

@router.post("/login")
def login_user(credentials: UserLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == credentials.email).first()
    
    # 1. Verify existence and password
    if not user or not verify_password(credentials.password, user.password_hash):
        return error_response("INVALID_CREDENTIALS", "Invalid email or password", status_code=status.HTTP_401_UNAUTHORIZED)
    
    # 2. Reject inactive users
    if not user.is_active:
        return error_response("ACCOUNT_INACTIVE", "This account has been deactivated. Please contact support.", status_code=status.HTTP_403_FORBIDDEN)
    
    token = create_access_token(data={"sub": user.email, "user_id": user.id, "role": "user"})
    user_data = UserResponse.model_validate(user).model_dump()
    
    return success_response(
        data={
            "access_token": token,
            "token_type": "bearer",
            "user": user_data
        },
        message="Login successful"
    )

@router.post("/logout")
def logout_user(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    uid, login = current_user.id, current_user.login_id
    locked_user(db, uid)
    db.merge(RevokedLogin(login=login, expires=current_user.login_expiry))
    db.query(CallDevice).filter_by(user_id=uid, login=login).delete()
    current_user.fcm_token = None
    for call in db.query(Call).filter(Call.status.in_(ACTIVE), or_(
            Call.winner_login == login, Call.victim_login == login)).order_by(Call.id).with_for_update():
        close(db, call, "ENDED", "Participant signed out")
    db.commit()
    return success_response(message="Signed out")


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    user_data = UserResponse.model_validate(current_user).model_dump()
    return success_response(data=user_data, message="User details fetched successfully")

@router.put("/profile")
def update_profile(update_data: dict, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if "phone_number" in update_data and update_data["phone_number"]:
        current_user = locked_user(db, current_user.id)
        new_number = phone(str(update_data["phone_number"]))
        if new_number != phone(current_user.phone_number, False):
            db.query(Pairing).filter_by(user_id=current_user.id).delete()
            for row in db.query(EmergencyContact).filter_by(contact_user_id=current_user.id).with_for_update():
                remove_consent(db, row.user_id, current_user.id)
                row.status = "REVOKED"
                row.paired_at = None
        current_user.phone_number = new_number
    if "full_name" in update_data and update_data["full_name"]:
        current_user.full_name = update_data["full_name"]
    db.commit()
    db.refresh(current_user)
    user_data = UserResponse.model_validate(current_user).model_dump()
    return success_response(data=user_data, message="Profile updated successfully")

@router.post("/fcm-token")
def update_fcm_token(token_data: FCMTokenUpdate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    uid, login = current_user.id, current_user.login_id
    token = token_data.fcm_token.strip()
    if len(token) > 2048 or (not token and token_data.fcm_token):
        return error_response("INVALID_TOKEN", "Invalid registration", 422)
    installation = sha256((token_data.installation_id or login).encode()).hexdigest()
    digest = sha256(token.encode()).hexdigest()
    locked_user(db, uid)
    if db.query(RevokedLogin).filter_by(login=login).with_for_update().first():
        return error_response("REVOKED", "Please sign in again", 401)
    current_user.fcm_token = None
    if token:
        db.query(CallDevice).filter(or_(CallDevice.token_digest == digest,
            CallDevice.installation == installation, CallDevice.login == login)).delete(synchronize_session=False)
        db.add(CallDevice(installation=installation, user_id=uid, login=login, token_digest=digest,
                          token=token, expires=current_user.login_expiry))
    else:
        db.query(CallDevice).filter_by(login=login, user_id=uid).delete()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return error_response("CONFLICT", "Retry device registration", 409)
    return success_response(message="Registration updated")
