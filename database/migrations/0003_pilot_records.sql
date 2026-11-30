-- DIAVIFIN V0.4: additive DDL for the pilot ONLY.
-- Prerequisites: V0.3b pilot_workspaces and pilot_users, same database/schema.
-- PostgreSQL compilation verified, execution not tested in delivery environment.
-- Stop server and back up before running. Never point at a production database.
-- Do not use this as a migration of the 126-table business foundation.
-- Data backfill: python -m backend.migrate_records --apply (same database URL).
BEGIN;
CREATE TABLE IF NOT EXISTS pilot_records (
	workspace_id VARCHAR(36) NOT NULL, 
	record_id VARCHAR(128) NOT NULL, 
	form_code VARCHAR(200) NOT NULL, 
	company_id VARCHAR(128), 
	fiscal_year_id VARCHAR(128), 
	status VARCHAR(16) NOT NULL, 
	deleted BOOLEAN NOT NULL, 
	revision INTEGER NOT NULL, 
	payload TEXT NOT NULL, 
	PRIMARY KEY (workspace_id, record_id), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id)
);
CREATE INDEX IF NOT EXISTS ix_pilot_records_scope ON pilot_records (workspace_id, form_code, fiscal_year_id, deleted, status);
CREATE TABLE IF NOT EXISTS pilot_record_events (
	workspace_id VARCHAR(36) NOT NULL, 
	record_id VARCHAR(128) NOT NULL, 
	revision INTEGER NOT NULL, 
	form_code VARCHAR(200) NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	created INTEGER NOT NULL, 
	action VARCHAR(32) NOT NULL, 
	payload TEXT NOT NULL, 
	PRIMARY KEY (workspace_id, record_id, revision), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id), 
	FOREIGN KEY(actor_id) REFERENCES pilot_users (id)
);
CREATE TABLE IF NOT EXISTS pilot_record_checkpoints (
	workspace_id VARCHAR(36) NOT NULL, 
	revision INTEGER NOT NULL, 
	PRIMARY KEY (workspace_id), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id)
);
COMMIT;
