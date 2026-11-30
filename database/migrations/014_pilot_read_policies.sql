-- RC6 additive; execute on an isolated candidate database first.
BEGIN;
CREATE TABLE IF NOT EXISTS pilot_read_policies (
    workspace_id varchar(36) NOT NULL,
    user_id varchar(36) NOT NULL,
    policy text NOT NULL,
    PRIMARY KEY (workspace_id, user_id),
    FOREIGN KEY (workspace_id, user_id)
        REFERENCES pilot_memberships (workspace_id, user_id) ON DELETE CASCADE
);
COMMIT;
