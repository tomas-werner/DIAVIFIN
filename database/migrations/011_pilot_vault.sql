-- RC2 pilot ONLY, not normalized ledger. Compiled PostgreSQL DDL; execution not tested.
-- Stop server, backup and validate on a disposable DB first.
BEGIN;
CREATE TABLE IF NOT EXISTS pilot_vault_documents (
	workspace_id VARCHAR(36) NOT NULL, 
	id VARCHAR(36) NOT NULL, 
	name VARCHAR(180) NOT NULL, 
	category VARCHAR(24) NOT NULL, 
	scope VARCHAR(16) NOT NULL, 
	reference VARCHAR(180) NOT NULL, 
	record_id VARCHAR(128) NOT NULL, 
	year_id VARCHAR(128) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	size INTEGER NOT NULL, 
	media_type VARCHAR(64) NOT NULL, 
	key_id VARCHAR(64) NOT NULL, 
	nonce BYTEA NOT NULL, 
	ciphertext BYTEA NOT NULL, 
	created INTEGER NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	withdrawn BOOLEAN NOT NULL, 
	PRIMARY KEY (workspace_id, id), 
	CONSTRAINT uq_pilot_vault_hash UNIQUE (workspace_id, scope, sha256), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id), 
	FOREIGN KEY(actor_id) REFERENCES pilot_users (id)
);
CREATE TABLE IF NOT EXISTS pilot_vault_events (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	document_id VARCHAR(36) NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	created INTEGER NOT NULL, 
	action VARCHAR(24) NOT NULL, 
	reason VARCHAR(300) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(workspace_id, document_id) REFERENCES pilot_vault_documents (workspace_id, id), 
	FOREIGN KEY(actor_id) REFERENCES pilot_users (id)
);
COMMIT;
