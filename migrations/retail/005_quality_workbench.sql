GRANT SELECT ON app.run_feedback TO commercepilot_retail_app;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'commercepilot_eval_review') THEN
        CREATE ROLE commercepilot_eval_review LOGIN NOINHERIT;
    END IF;
END $$;

-- Review can display a case's inputs and scored results. The frozen answers
-- table remains restricted to the evaluation administrator.
CREATE OR REPLACE VIEW evaluation.review_datasets AS
SELECT split, version, sha256, created_at, jsonb_array_length(cases) AS case_count
FROM evaluation.dataset_versions;

CREATE OR REPLACE VIEW evaluation.review_case_inputs AS
SELECT d.split, d.version, entry->>'case_id' AS case_id,
       entry->'turns' AS turns, entry->'retrieval'->>'query' AS retrieval_query
FROM evaluation.dataset_versions d
CROSS JOIN LATERAL jsonb_array_elements(d.cases) AS entry;

GRANT USAGE ON SCHEMA evaluation, observability TO commercepilot_eval_review;
GRANT SELECT ON evaluation.review_datasets, evaluation.review_case_inputs,
    evaluation.eval_runs, evaluation.eval_case_results, evaluation.bad_cases,
    observability.runs, observability.run_events TO commercepilot_eval_review;
