CREATE TABLE deliveries (
    tracking_code text PRIMARY KEY,
    status text NOT NULL,
    updated_at timestamptz NOT NULL,
    details jsonb NOT NULL
);
CREATE INDEX deliveries_updated ON deliveries (updated_at DESC, tracking_code);
CREATE INDEX deliveries_status_updated ON deliveries (status, updated_at DESC, tracking_code);

CREATE TABLE sync_state (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    checkpoint timestamptz NOT NULL
);
