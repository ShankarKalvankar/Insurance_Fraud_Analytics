from fastapi import APIRouter, Depends, HTTPException, Query

from ..deps import current_user, get_duck, get_session
from ..services import model_service as ms
from ..services import settings_service as st

router = APIRouter(tags=["model"], dependencies=[Depends(current_user)])


@router.get("/model/metrics")
def model_metrics(curves: bool = False):
    m = ms.load_metrics(curves)
    if m is None:
        raise HTTPException(404, "No metrics yet. Run: python backend/scripts/train_models.py")
    return m


@router.get("/model/threshold")
def model_threshold(
    value: float = Query(...),
    score: str = Query("hybrid", pattern="^(hybrid|ml_prob|rule_score)$"),
    con=Depends(get_duck),
    session=Depends(get_session),
):
    return ms.threshold_report(con, st.effective(session), score, value)


@router.get("/model/threshold-sweep")
def model_threshold_sweep(con=Depends(get_duck), session=Depends(get_session)):
    return ms.threshold_sweep(con, st.effective(session))
