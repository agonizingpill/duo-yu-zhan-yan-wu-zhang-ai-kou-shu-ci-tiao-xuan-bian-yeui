from src.audit import record
from src.errors import conflict, missing

HOLD_MINUTES = 30

TASK_VIEW = """
SELECT t.id, t.pair_id, t.target_language, t.status, t.claimed_by, t.claimed_at, t.deadline,
       t.closed_by, t.closed_at, t.created_at,
       p.origin_code, p.target_code, p.note AS pair_note, p.approver,
       a.spoken_text AS origin_text, b.spoken_text AS target_text
FROM review_tasks t
JOIN approved_pairs p ON p.id=t.pair_id
JOIN cue_terms a ON a.code=p.origin_code
JOIN cue_terms b ON b.code=p.target_code
"""

# 派单顺序：眼下没人复核的语种优先；同语种按最近算完的候选扫描，
# 现用译词未进前五的先派，其余按扫描前两名分差从小到大派，最后按任务先后兜底。
NEXT_IN_QUEUE = """
SELECT t.id, t.target_language
FROM review_tasks t
JOIN approved_pairs p ON p.id=t.pair_id
LEFT JOIN LATERAL (
    SELECT s.id AS scan_id
    FROM candidate_scans s
    WHERE s.origin_code=p.origin_code AND s.target_language=p.target_language
      AND s.status='ready'
    ORDER BY s.completed_at DESC, s.id DESC
    LIMIT 1
) latest ON true
WHERE t.status='open'
ORDER BY
    EXISTS (SELECT 1 FROM review_tasks busy
            WHERE busy.status='claimed' AND busy.target_language=t.target_language),
    EXISTS (SELECT 1 FROM proposed_pairs pp
            WHERE pp.scan_id=latest.scan_id AND pp.target_code=p.target_code),
    (SELECT top1.similarity - top2.similarity
     FROM (SELECT similarity FROM proposed_pairs WHERE scan_id=latest.scan_id AND rank=1) top1,
          (SELECT similarity FROM proposed_pairs WHERE scan_id=latest.scan_id AND rank=2) top2),
    t.id
LIMIT 1
FOR UPDATE OF t SKIP LOCKED
"""


def reclaim_expired(db):
    rows = db.execute(
        """WITH expired AS (
            SELECT id, pair_id, claimed_by FROM review_tasks
            WHERE status='claimed' AND deadline < now()
        )
        UPDATE review_tasks t
        SET status='open', claimed_by=NULL, claimed_at=NULL, deadline=NULL
        FROM expired
        WHERE t.id=expired.id AND t.status='claimed'
        RETURNING t.id, expired.pair_id, expired.claimed_by AS was_held_by"""
    ).fetchall()
    for row in rows:
        record(db, "system", "reclaim_review", row["id"],
               pair_id=row["pair_id"], was_held_by=row["was_held_by"])
    return rows


def claim(db, user):
    reclaim_expired(db)
    held = db.execute(
        TASK_VIEW + " WHERE t.status='claimed' AND t.claimed_by=%s",
        (user["username"],),
    ).fetchone()
    if held:
        raise conflict("review_in_hand", "手头的复核交回后才能再领下一条", task=held["id"])
    next_task = db.execute(NEXT_IN_QUEUE).fetchone()
    if next_task is None:
        raise conflict("queue_empty", "当前没有待领取的复核")
    db.execute(
        """UPDATE review_tasks
        SET status='claimed', claimed_by=%s, claimed_at=now(),
            deadline=now() + make_interval(mins => %s)
        WHERE id=%s""",
        (user["username"], HOLD_MINUTES, next_task["id"]),
    )
    record(db, user["username"], "claim_review", next_task["id"],
           language=next_task["target_language"])
    return db.execute(TASK_VIEW + " WHERE t.id=%s", (next_task["id"],)).fetchone()


def submit(db, task_id, form, user):
    reclaim_expired(db)
    task = db.execute(
        "SELECT id, pair_id, status, claimed_by FROM review_tasks WHERE id=%s FOR UPDATE",
        (task_id,),
    ).fetchone()
    if task is None:
        raise missing("复核任务", task_id)
    live = task["status"] == "claimed" and task["claimed_by"] == user["username"]
    if live:
        db.execute(
            "UPDATE review_tasks SET status='closed', closed_by=%s, closed_at=now() WHERE id=%s",
            (user["username"], task_id),
        )
    entry = db.execute(
        """INSERT INTO review_records (task_id,reviewer,note,applied)
        VALUES (%s,%s,%s,%s) RETURNING *""",
        (task_id, user["username"], form.note, live),
    ).fetchone()
    record(db, user["username"], "close_review" if live else "late_review", task_id,
           pair_id=task["pair_id"], applied=live)
    return db.execute(TASK_VIEW + " WHERE t.id=%s", (task_id,)).fetchone(), entry


def board(db, user):
    reclaim_expired(db)
    mine = db.execute(
        TASK_VIEW + " WHERE t.status='claimed' AND t.claimed_by=%s",
        (user["username"],),
    ).fetchone()
    queue = db.execute(
        """SELECT target_language,
                  count(*) FILTER (WHERE status='open') AS waiting,
                  count(*) FILTER (WHERE status='claimed') AS claimed
        FROM review_tasks WHERE status IN ('open','claimed')
        GROUP BY target_language ORDER BY target_language"""
    ).fetchall()
    records = db.execute(
        """SELECT r.id, r.task_id, r.reviewer, r.note, r.applied, r.submitted_at,
                  p.origin_code, p.target_code, p.target_language
        FROM review_records r
        JOIN review_tasks t ON t.id=r.task_id
        JOIN approved_pairs p ON p.id=t.pair_id
        ORDER BY r.id DESC LIMIT 10"""
    ).fetchall()
    return {"mine": mine, "queue": queue, "records": records}


def requeue_on_approve(db, *, pair_id, language, superseded_id, actor):
    if superseded_id is not None:
        voided = db.execute(
            """UPDATE review_tasks SET status='void'
            WHERE pair_id=%s AND status IN ('open','claimed') RETURNING id""",
            (superseded_id,),
        ).fetchall()
        for task in voided:
            record(db, actor, "void_review", task["id"], pair_id=superseded_id)
    task = db.execute(
        "INSERT INTO review_tasks (pair_id,target_language) VALUES (%s,%s) RETURNING id",
        (pair_id, language),
    ).fetchone()
    record(db, actor, "queue_review", task["id"], pair_id=pair_id, language=language)
