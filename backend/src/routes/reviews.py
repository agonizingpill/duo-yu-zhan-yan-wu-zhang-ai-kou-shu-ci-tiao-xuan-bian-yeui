from fastapi import APIRouter, Depends
from psycopg.errors import UniqueViolation

from src.auth import allow, current
from src.db import connect
from src.enums import Role
from src.errors import conflict
from src.schemas import ReviewIn
from src.services import reviews

router = APIRouter(prefix="/matching/reviews", tags=["映射复核"])


@router.get("")
def board(user=Depends(current)):
    with connect() as db:
        return reviews.board(db, user)


@router.post("/claim", status_code=201)
def claim(user=Depends(allow(Role.REVIEWER))):
    try:
        with connect() as db:
            return reviews.claim(db, user)
    except UniqueViolation:
        raise conflict("review_in_hand", "手头的复核交回后才能再领下一条")


@router.post("/{task_id}/submit", status_code=201)
def submit(task_id: int, form: ReviewIn, user=Depends(allow(Role.REVIEWER))):
    with connect() as db:
        task, entry = reviews.submit(db, task_id, form, user)
    return {"task": task, "record": entry, "applied": entry["applied"]}
