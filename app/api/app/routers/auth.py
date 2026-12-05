from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import config
from ..clock import get_now
from ..db import get_db
from ..models import User
from ..schemas import LoginIn, RegisterIn
from ..security import DUMMY_HASH, create_token, current_user, hash_password, verify_password
from ..serializers import user_out

router = APIRouter(prefix="/api")


@router.post("/auth/register", status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db), now: datetime = Depends(get_now)):
    user = User(email=body.email, password_hash=hash_password(body.password),
                display_name=body.display_name, created_at=now)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "email_taken")
    return user_out(user)


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = None if "\x00" in email else db.scalar(select(User).where(User.email == email))
    ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not ok:
        raise HTTPException(401, "invalid_credentials")
    return {"access_token": create_token(user.id), "token_type": "bearer", "expires_in": config.JWT_TTL_S}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)
