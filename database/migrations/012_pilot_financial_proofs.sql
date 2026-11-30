-- RC3 pilot only. PostgreSQL DDL compiled, not executed.
BEGIN;
CREATE TABLE IF NOT EXISTS pilot_financial_proofs (
	workspace_id VARCHAR(36) NOT NULL, 
	report_id VARCHAR(128) NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	source_revision INTEGER NOT NULL, 
	source_digest VARCHAR(64) NOT NULL, 
	payload_sha256 VARCHAR(64) NOT NULL, 
	created VARCHAR(48) NOT NULL, 
	PRIMARY KEY (workspace_id, report_id), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id), 
	FOREIGN KEY(actor_id) REFERENCES pilot_users (id)
);
COMMIT;
