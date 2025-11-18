-- ============================================
-- 1. Create ENUM type for job status
-- ============================================
CREATE TYPE job_status_enum AS ENUM (
    'queued',
    'running',
    'failed',
    'success',
    'cancelled'
);

-- ============================================
-- 2. Create job_status table
-- ============================================
CREATE TABLE job_status (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    name VARCHAR(255) NOT NULL CHECK (length(name) > 0),

    start_time TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    end_time   TIMESTAMPTZ,

    status job_status_enum NOT NULL DEFAULT 'queued',

    -- Generated column for run duration
    duration_seconds INTEGER GENERATED ALWAYS AS
        (EXTRACT(EPOCH FROM (end_time - start_time))) STORED,

    triggered_by TEXT NOT NULL DEFAULT 'scheduler',

    host_machine TEXT,

    error_message TEXT,
    error_details TEXT,

    retry_count INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),

    correlation_id UUID,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    progress_percent NUMERIC(5,2)
        NOT NULL DEFAULT 0.00
        CHECK (progress_percent >= 0 AND progress_percent <= 100),

    priority INTEGER CHECK (priority >= 0),

    -- Use JSONB for tags for flexibility
    tags JSONB CHECK (tags IS NULL OR jsonb_typeof(tags) = 'array'),

    next_scheduled_run TIMESTAMPTZ,

    -- Ensure end_time cannot be before start_time
    CHECK (end_time IS NULL OR end_time >= start_time)
);

-- ============================================
-- 3. Index Strategy
-- ============================================

-- Basic helpful indexes
CREATE INDEX idx_job_status_name ON job_status(name);
CREATE INDEX idx_job_status_status ON job_status(status);
CREATE INDEX idx_job_status_start_time_desc ON job_status(start_time DESC);
CREATE INDEX idx_job_status_correlation_id ON job_status(correlation_id);

-- Tags index (GIN for JSONB)
CREATE INDEX idx_job_status_tags_gin ON job_status USING GIN (tags);

-- Partial index: failed jobs
CREATE INDEX idx_job_status_failed
    ON job_status(status, end_time)
    WHERE status = 'failed';

-- Partial index: running jobs
CREATE INDEX idx_job_status_running
    ON job_status(start_time)
    WHERE status = 'running';