\set ON_ERROR_STOP on

BEGIN;
\ir query_history.sql
GRANT SELECT, INSERT, UPDATE, DELETE ON query_conversation TO commercepilot;
GRANT SELECT, INSERT ON query_turn TO commercepilot;
COMMIT;
