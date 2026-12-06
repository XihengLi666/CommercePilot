\set ON_ERROR_STOP on
\getenv catalog_password COMMERCEPILOT_CATALOG_PASSWORD

BEGIN;
CREATE EXTENSION vector;
CREATE ROLE commercepilot LOGIN PASSWORD :'catalog_password';

CREATE TABLE catalog_product (
    sku text PRIMARY KEY,
    name text NOT NULL,
    category text NOT NULL CHECK (category IN ('laptop', 'workstation', 'accessory')),
    ram_gb integer NOT NULL CHECK (ram_gb >= 0),
    vram_gb integer NOT NULL CHECK (vram_gb >= 0),
    cuda boolean NOT NULL,
    cpu text NOT NULL,
    gpu text NOT NULL,
    description text NOT NULL,
    spec_version integer NOT NULL CHECK (spec_version > 0),
    synthetic boolean NOT NULL CHECK (synthetic)
);

CREATE TABLE knowledge_document (
    doc_id text NOT NULL,
    title text NOT NULL,
    body text NOT NULL,
    source_uri text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    checksum text NOT NULL,
    synthetic boolean NOT NULL CHECK (synthetic),
    PRIMARY KEY (doc_id, version)
);

GRANT SELECT, INSERT ON catalog_product, knowledge_document TO commercepilot;
COMMIT;
