CREATE TABLE IF NOT EXISTS app.local_sessions (
    owner_id uuid PRIMARY KEY,
    token_hash text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS app.operation_threads (
    thread_id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES app.local_sessions,
    requirements_version integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS app.workflow_runs (
    run_id uuid PRIMARY KEY,
    thread_id uuid NOT NULL REFERENCES app.operation_threads,
    request_hash text NOT NULL,
    response jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (thread_id, run_id)
);

CREATE TABLE IF NOT EXISTS app.workflow_artifacts (
    artifact_id uuid PRIMARY KEY REFERENCES app.workflow_runs(run_id),
    payload jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS app.workflow_reports (
    report_id uuid PRIMARY KEY,
    thread_id uuid NOT NULL REFERENCES app.operation_threads,
    domain text NOT NULL CHECK (domain IN ('business', 'market', 'supply', 'marketing')),
    snapshot_id text NOT NULL REFERENCES business.business_snapshots,
    dependency_hash text NOT NULL,
    rebound_from uuid REFERENCES app.workflow_reports,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS workflow_reports_dependencies
    ON app.workflow_reports(thread_id, domain, dependency_hash, created_at DESC);

CREATE TABLE IF NOT EXISTS app.workflow_proposals (
    proposal_id uuid PRIMARY KEY,
    run_id uuid NOT NULL UNIQUE,
    thread_id uuid NOT NULL,
    requirements_version integer NOT NULL,
    snapshot_id text NOT NULL REFERENCES business.business_snapshots,
    policy_version integer NOT NULL,
    model_version integer NOT NULL,
    kind text NOT NULL CHECK (kind IN ('campaign', 'direct_discount')),
    frozen_request jsonb NOT NULL,
    payload jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('pending', 'invalidated', 'approved', 'rejected')),
    decided_at timestamptz,
    FOREIGN KEY (thread_id, run_id) REFERENCES app.workflow_runs(thread_id, run_id)
);
CREATE INDEX IF NOT EXISTS workflow_proposals_latest
    ON app.workflow_proposals(thread_id, requirements_version, status);

GRANT SELECT, INSERT ON app.local_sessions TO commercepilot_retail_app;
GRANT SELECT, INSERT, UPDATE ON app.operation_threads, app.workflow_runs,
    app.workflow_proposals, app.workflow_reports TO commercepilot_retail_app;
GRANT SELECT, INSERT ON app.workflow_artifacts TO commercepilot_retail_app;
