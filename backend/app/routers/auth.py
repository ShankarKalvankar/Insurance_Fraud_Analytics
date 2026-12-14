from fastapi import APIRouter, Depends, HTTPException

from ..deps import check_credentials, current_user, get_session, make_token
from ..schemas import LoginIn, TokenOut
from ..services.audit_service import audit

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn, session=Depends(get_session)):
    if not check_credentials(body.username, body.password):
        audit(session, body.username[:50], "auth.login_failed", "user", body.username[:50])
        raise HTTPException(401, "Wrong username or password")
    audit(session, body.username, "auth.login", "user", body.username)
    return TokenOut(access_token=make_token(body.username), username=body.username)


@router.get("/me")
def me(user: str = Depends(current_user)):
    return {"username": user}
