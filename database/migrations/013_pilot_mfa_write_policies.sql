-- RC5 additive pilot migration; PostgreSQL syntax. No plaintext secrets.
-- Use a verified backup and an isolated recipe database. Application create_all
-- also provisions these tables. Existing memberships remain compatible unless
-- DIAVIFIN_REQUIRE_WRITE_POLICY=1 is configured. No factors are provisioned here.
BEGIN;
CREATE TABLE IF NOT EXISTS pilot_mfa_credentials (
    user_id VARCHAR(36) NOT NULL PRIMARY KEY REFERENCES pilot_users(id),
    nonce BYTEA NOT NULL,
    ciphertext BYTEA NOT NULL,
    last_counter INTEGER NOT NULL,
    created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS pilot_write_policies (
    workspace_id VARCHAR(36) NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    policy TEXT NOT NULL,
    PRIMARY KEY (workspace_id, user_id),
    FOREIGN KEY (workspace_id, user_id) REFERENCES pilot_memberships(workspace_id, user_id) ON DELETE CASCADE
);
COMMIT;
