CREATE TABLE IF NOT EXISTS app.knowledge_chunks (
    snapshot_id text NOT NULL,
    doc_id text NOT NULL,
    version integer NOT NULL,
    chunk_index integer NOT NULL,
    embedding_model text NOT NULL,
    body text NOT NULL,
    checksum text NOT NULL,
    lexemes tsvector NOT NULL,
    embedding vector NOT NULL,
    owner_id text,
    PRIMARY KEY (snapshot_id, doc_id, version, chunk_index, embedding_model),
    FOREIGN KEY (snapshot_id, doc_id, version) REFERENCES business.knowledge_documents
);
CREATE INDEX IF NOT EXISTS knowledge_chunks_lexemes_idx ON app.knowledge_chunks USING gin (lexemes);
GRANT USAGE ON SCHEMA app TO commercepilot_retail_app;
GRANT SELECT ON app.knowledge_chunks TO commercepilot_retail_app;
