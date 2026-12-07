-- One row = one encrypted record.
-- The same table is used for every mode; the load test empties it before each trial.
CREATE TABLE IF NOT EXISTS bench_records (
    id           bigserial   PRIMARY KEY,
    mode         text        NOT NULL,   -- plain | classical | pqc | hybrid
    key_material bytea       NOT NULL,   -- RSA-wrapped secret and/or ML-KEM ciphertext (empty for plain)
    nonce        bytea       NOT NULL,   -- 12-byte AES-GCM nonce (empty for plain)
    ciphertext   bytea       NOT NULL,   -- AES-256-GCM output: record + 16-byte tag (the record itself for plain)
    created_at   timestamptz NOT NULL DEFAULT now()
);
