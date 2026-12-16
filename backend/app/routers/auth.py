from fastapi import APIRouter, Depends, HTTPException, Response

from ..config import get_settings
from ..deps import SESSION_COOKIE, check_credentials, current_user, get_session, make_token
from ..schemas import LoginIn, TokenOut
from ..services.audit_service import audit

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn, response: Response, session=Depends(get_session)):
    if not check_credentials(body.username, body.password):
        audit(session, body.username[:50], "auth.login_failed", "user", body.username[:50])
        raise HTTPException(401, "Wrong username or password")
    audit(session, body.username, "auth.login", "user", body.username)
    token = make_token(body.username)
    # HttpOnly cookie as well as the token in the body: a refresh keeps you signed in even if the browser drops local storage
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=get_settings().jwt_hours * 3600,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return TokenOut(access_token=token, username=body.username)


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: str = Depends(current_user)):
    return {"username": user}
