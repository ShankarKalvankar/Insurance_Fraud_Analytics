from fastapi import APIRouter, Depends, HTTPException

from ..deps import current_user, get_session
from ..schemas import SettingsIn
from ..services import settings_service as st

router = APIRouter(tags=["settings"])


@router.get("/settings")
def get_settings_(session=Depends(get_session), _=Depends(current_user)):
    return {"current": st.effective(session), "defaults": st.defaults()}


@router.put("/settings")
def put_settings(body: SettingsIn, session=Depends(get_session), user: str = Depends(current_user)):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "No settings given")
    try:
        return {"current": st.update(session, user, changes)}
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
