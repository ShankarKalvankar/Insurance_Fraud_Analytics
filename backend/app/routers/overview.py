from fastapi import APIRouter, Depends

from ..deps import current_user, get_duck, get_session
from ..models_sql import AlertAck
from ..services import overview_service as ov
from ..services import settings_service as st

router = APIRouter(tags=["overview"], dependencies=[Depends(current_user)])


@router.get("/overview")
def overview(con=Depends(get_duck), session=Depends(get_session)):
    acked = {a.alert_id for a in session.query(AlertAck).all()}
    return ov.overview(con, st.effective(session), acked)
