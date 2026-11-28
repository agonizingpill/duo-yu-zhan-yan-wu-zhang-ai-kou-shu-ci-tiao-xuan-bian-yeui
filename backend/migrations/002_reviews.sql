CREATE TABLE IF NOT EXISTS review_tasks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pair_id bigint NOT NULL REFERENCES approved_pairs(id) ON DELETE CASCADE,
    target_language text NOT NULL CHECK (target_language IN ('zh','en','ja')),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','claimed','closed','void')),
    claimed_by text,
    claimed_at timestamptz,
    deadline timestamptz,
    closed_by text,
    closed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_review_task
    ON review_tasks(pair_id) WHERE status IN ('open','claimed');
CREATE UNIQUE INDEX IF NOT EXISTS one_claimed_task_per_reviewer
    ON review_tasks(claimed_by) WHERE status = 'claimed';
CREATE INDEX IF NOT EXISTS review_task_queue
    ON review_tasks(status,target_language);
CREATE TABLE IF NOT EXISTS review_records (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id bigint NOT NULL REFERENCES review_tasks(id) ON DELETE CASCADE,
    reviewer text NOT NULL,
    note text NOT NULL,
    applied boolean NOT NULL,
    submitted_at timestamptz NOT NULL DEFAULT now()
);
