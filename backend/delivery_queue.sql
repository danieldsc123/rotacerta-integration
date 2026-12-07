ALTER TABLE deliveries
    ADD COLUMN IF NOT EXISTS summary jsonb,
    ADD COLUMN IF NOT EXISTS detail_updated_at timestamptz,
    ADD COLUMN IF NOT EXISTS detail_pending boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS detail_priority timestamptz,
    ADD COLUMN IF NOT EXISTS detail_failures integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS detail_retry_at timestamptz NOT NULL DEFAULT now();

-- Preserva os detalhes e o checkpoint das instalações existentes.
UPDATE deliveries
SET summary = jsonb_build_object(
        'codigo_rastreio', tracking_code,
        'nota_fiscal', details->'nota_fiscal',
        'destinatario', jsonb_build_object(
            'nome', details->'destinatario'->'nome',
            'cidade', details->'destinatario'->'cidade',
            'uf', details->'destinatario'->'uf'
        ),
        'status', status,
        'atualizado_em', details->'atualizado_em'
    ),
    detail_updated_at = updated_at
WHERE summary IS NULL;

ALTER TABLE deliveries ALTER COLUMN summary SET NOT NULL;

CREATE INDEX IF NOT EXISTS deliveries_pending
    ON deliveries (detail_priority DESC NULLS LAST, updated_at DESC, tracking_code)
    WHERE detail_pending;
