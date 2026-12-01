-- RC12 canonical pilot schema: compiled from SQLAlchemy metadata.

-- Empty disposable database ONLY. Not the normalized financial foundation.

-- Not a migration of existing tables; no execution implied.

BEGIN;

CREATE TABLE pilot_login_limits (
	login VARCHAR(80) NOT NULL, 
	window_start INTEGER NOT NULL, 
	count INTEGER NOT NULL, 
	PRIMARY KEY (login)
);

CREATE TABLE pilot_users (
	id VARCHAR(36) NOT NULL, 
	login VARCHAR(80) NOT NULL, 
	name VARCHAR(160) NOT NULL, 
	password VARCHAR(256) NOT NULL, 
	admin BOOLEAN NOT NULL, 
	active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (login)
);

CREATE TABLE pilot_workspaces (
	id VARCHAR(36) NOT NULL, 
	label VARCHAR(160) NOT NULL, 
	revision INTEGER NOT NULL, 
	state TEXT NOT NULL, 
	editors TEXT NOT NULL, 
	company_id VARCHAR(128), 
	PRIMARY KEY (id)
);

CREATE TABLE pilot_admin_events (
	id VARCHAR(36) NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	created INTEGER NOT NULL, 
	action VARCHAR(80) NOT NULL, 
	target VARCHAR(200) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(actor_id) REFERENCES pilot_users (id)
);

CREATE TABLE pilot_financial_proofs (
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

CREATE TABLE pilot_memberships (
	workspace_id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	role VARCHAR(16) NOT NULL, 
	PRIMARY KEY (workspace_id, user_id), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id), 
	FOREIGN KEY(user_id) REFERENCES pilot_users (id)
);

CREATE TABLE pilot_mfa_credentials (
	user_id VARCHAR(36) NOT NULL, 
	nonce BYTEA NOT NULL, 
	ciphertext BYTEA NOT NULL, 
	last_counter INTEGER NOT NULL, 
	created INTEGER NOT NULL, 
	PRIMARY KEY (user_id), 
	FOREIGN KEY(user_id) REFERENCES pilot_users (id)
);

CREATE TABLE pilot_record_checkpoints (
	workspace_id VARCHAR(36) NOT NULL, 
	revision INTEGER NOT NULL, 
	PRIMARY KEY (workspace_id), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id)
);

CREATE TABLE pilot_record_events (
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

CREATE TABLE pilot_records (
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

CREATE INDEX ix_pilot_records_scope ON pilot_records (workspace_id, form_code, fiscal_year_id, deleted, status);

CREATE TABLE pilot_sessions (
	digest VARCHAR(64) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	expires INTEGER NOT NULL, 
	PRIMARY KEY (digest), 
	FOREIGN KEY(user_id) REFERENCES pilot_users (id)
);

CREATE TABLE pilot_team_tasks (
	workspace_id VARCHAR(36) NOT NULL, 
	id VARCHAR(36) NOT NULL, 
	title VARCHAR(160) NOT NULL, 
	mission VARCHAR(120) NOT NULL, 
	description TEXT NOT NULL, 
	assignee VARCHAR(36) NOT NULL, 
	creator VARCHAR(36) NOT NULL, 
	due_on VARCHAR(10) NOT NULL, 
	priority VARCHAR(12) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	revision INTEGER NOT NULL, 
	submitted_by VARCHAR(36), 
	approved_by VARCHAR(36), 
	created INTEGER NOT NULL, 
	updated INTEGER NOT NULL, 
	minutes INTEGER NOT NULL, 
	PRIMARY KEY (workspace_id, id), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id), 
	FOREIGN KEY(assignee) REFERENCES pilot_users (id), 
	FOREIGN KEY(creator) REFERENCES pilot_users (id), 
	FOREIGN KEY(submitted_by) REFERENCES pilot_users (id), 
	FOREIGN KEY(approved_by) REFERENCES pilot_users (id)
);

CREATE INDEX ix_pilot_team_tasks_scope ON pilot_team_tasks (workspace_id, status, assignee, due_on);

CREATE TABLE pilot_vault_documents (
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

CREATE TABLE pilot_versions (
	workspace_id VARCHAR(36) NOT NULL, 
	revision INTEGER NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	created INTEGER NOT NULL, 
	state TEXT NOT NULL, 
	summary VARCHAR(240) NOT NULL, 
	PRIMARY KEY (workspace_id, revision), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id), 
	FOREIGN KEY(actor_id) REFERENCES pilot_users (id)
);

CREATE TABLE pilot_read_policies (
	workspace_id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	policy TEXT NOT NULL, 
	PRIMARY KEY (workspace_id, user_id), 
	FOREIGN KEY(workspace_id, user_id) REFERENCES pilot_memberships (workspace_id, user_id) ON DELETE CASCADE
);

CREATE TABLE pilot_team_events (
	workspace_id VARCHAR(36) NOT NULL, 
	task_id VARCHAR(36) NOT NULL, 
	revision INTEGER NOT NULL, 
	actor VARCHAR(36) NOT NULL, 
	created INTEGER NOT NULL, 
	action VARCHAR(16) NOT NULL, 
	note TEXT NOT NULL, 
	minutes INTEGER NOT NULL, 
	work_date VARCHAR(10), 
	snapshot TEXT NOT NULL, 
	PRIMARY KEY (workspace_id, task_id, revision), 
	FOREIGN KEY(workspace_id, task_id) REFERENCES pilot_team_tasks (workspace_id, id), 
	FOREIGN KEY(actor) REFERENCES pilot_users (id)
);

CREATE TABLE pilot_vault_events (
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

CREATE TABLE pilot_workflow_policies (
	workspace_id VARCHAR(36) NOT NULL, 
	version INTEGER NOT NULL, 
	base_revision INTEGER NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	created INTEGER NOT NULL, 
	rules TEXT NOT NULL, 
	reason VARCHAR(500) NOT NULL, 
	PRIMARY KEY (workspace_id, version), 
	FOREIGN KEY(workspace_id, base_revision) REFERENCES pilot_versions (workspace_id, revision), 
	FOREIGN KEY(workspace_id) REFERENCES pilot_workspaces (id), 
	FOREIGN KEY(actor_id) REFERENCES pilot_users (id)
);

CREATE TABLE pilot_write_policies (
	workspace_id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	policy TEXT NOT NULL, 
	PRIMARY KEY (workspace_id, user_id), 
	FOREIGN KEY(workspace_id, user_id) REFERENCES pilot_memberships (workspace_id, user_id) ON DELETE CASCADE
);

COMMIT;
