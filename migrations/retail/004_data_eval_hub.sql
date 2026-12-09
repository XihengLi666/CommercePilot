CREATE INDEX IF NOT EXISTS workflow_threads_owner ON app.operation_threads(owner_id, thread_id);
CREATE INDEX IF NOT EXISTS workflow_runs_by_thread ON app.workflow_runs(thread_id, created_at DESC);
CREATE INDEX IF NOT EXISTS run_events_by_run ON observability.run_events(run_id, recorded_at);
ALTER TABLE observability.runs ADD COLUMN IF NOT EXISTS principal_id uuid;
ALTER TABLE observability.runs ADD COLUMN IF NOT EXISTS thread_id uuid;
ALTER TABLE observability.runs ADD COLUMN IF NOT EXISTS agent_variant text;
ALTER TABLE observability.runs ADD COLUMN IF NOT EXISTS model_id text;
ALTER TABLE observability.runs ADD COLUMN IF NOT EXISTS config_hash text;
ALTER TABLE observability.run_events ADD COLUMN IF NOT EXISTS span_id text;
ALTER TABLE observability.run_events ADD COLUMN IF NOT EXISTS parent_span_id text;
ALTER TABLE observability.run_events ADD COLUMN IF NOT EXISTS duration_ms double precision;

CREATE TABLE IF NOT EXISTS app.run_feedback (
    feedback_id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES app.workflow_runs,
    rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    note text NOT NULL CHECK (length(note) <= 500),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS run_feedback_by_run ON app.run_feedback(run_id);
GRANT INSERT ON app.run_feedback TO commercepilot_retail_app;

CREATE TABLE IF NOT EXISTS evaluation.dataset_versions (
    split text NOT NULL CHECK (split IN ('dev', 'holdout', 'regression')),
    version int NOT NULL CHECK (version > 0),
    sha256 text NOT NULL,
    source text NOT NULL,
    reviewer text NOT NULL,
    cases jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (split, version)
);

CREATE TABLE IF NOT EXISTS evaluation.eval_runs (
    eval_run_id uuid PRIMARY KEY,
    split text NOT NULL,
    version int NOT NULL,
    dataset_hash text NOT NULL,
    config jsonb NOT NULL,
    config_hash text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'completed', 'interrupted')),
    summary jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    FOREIGN KEY (split, version) REFERENCES evaluation.dataset_versions
);

CREATE TABLE IF NOT EXISTS evaluation.eval_case_results (
    result_id uuid PRIMARY KEY,
    eval_run_id uuid NOT NULL REFERENCES evaluation.eval_runs,
    case_id text NOT NULL,
    trial int NOT NULL CHECK (trial > 0),
    status text NOT NULL CHECK (status IN ('passed','failed','timeout','error',
                                          'evaluator_error','skipped')),
    details jsonb NOT NULL,
    UNIQUE (eval_run_id, case_id, trial)
);
CREATE INDEX IF NOT EXISTS eval_results_by_status ON evaluation.eval_case_results(eval_run_id, status);

CREATE TABLE IF NOT EXISTS evaluation.bad_cases (
    bad_case_id uuid PRIMARY KEY,
    run_id uuid REFERENCES app.workflow_runs,
    failed_result_id uuid REFERENCES evaluation.eval_case_results,
    verified_result_id uuid REFERENCES evaluation.eval_case_results,
    category text NOT NULL,
    description text NOT NULL,
    status text NOT NULL DEFAULT 'new' CHECK
        (status IN ('new','reviewed','regression_added','fixed','verified','rejected')),
    reviewer text,
    root_cause text,
    regression_case_id text,
    fix_commit text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (run_id IS NOT NULL OR failed_result_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS bad_cases_by_status ON evaluation.bad_cases(status, created_at);
