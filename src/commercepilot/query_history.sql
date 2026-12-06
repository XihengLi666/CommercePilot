CREATE TABLE IF NOT EXISTS query_conversation (
    id text PRIMARY KEY,
    owner_key text NOT NULL,
    title text NOT NULL,
    updated_at text NOT NULL,
    turn_count integer NOT NULL DEFAULT 0 CHECK (turn_count >= 0)
);

CREATE INDEX IF NOT EXISTS query_conversation_owner_recent
    ON query_conversation (owner_key, updated_at DESC, id);

CREATE TABLE IF NOT EXISTS query_turn (
    conversation_id text NOT NULL REFERENCES query_conversation(id) ON DELETE CASCADE,
    turn_number integer NOT NULL CHECK (turn_number > 0),
    request_id text NOT NULL,
    question text NOT NULL,
    answer_json text NOT NULL,
    PRIMARY KEY (conversation_id, turn_number),
    UNIQUE (conversation_id, request_id)
);
