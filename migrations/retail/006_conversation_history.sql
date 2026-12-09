ALTER TABLE app.operation_threads ADD COLUMN IF NOT EXISTS deleted_at timestamptz;
