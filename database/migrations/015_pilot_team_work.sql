-- RC8 additive. Run on an isolated candidate first. Not a normalized accounting migration.
BEGIN;
CREATE TABLE IF NOT EXISTS pilot_team_tasks (
    workspace_id varchar(36) NOT NULL REFERENCES pilot_workspaces(id),
    id varchar(36) NOT NULL,
    title varchar(160) NOT NULL,
    mission varchar(120) NOT NULL,
    description text NOT NULL,
    assignee varchar(36) NOT NULL REFERENCES pilot_users(id),
    creator varchar(36) NOT NULL REFERENCES pilot_users(id),
    due_on varchar(10) NOT NULL,
    priority varchar(12) NOT NULL,
    status varchar(16) NOT NULL,
    revision integer NOT NULL,
    submitted_by varchar(36) REFERENCES pilot_users(id),
    approved_by varchar(36) REFERENCES pilot_users(id),
    created integer NOT NULL,
    updated integer NOT NULL,
    minutes integer NOT NULL,
    PRIMARY KEY (workspace_id,id)
);
CREATE INDEX IF NOT EXISTS ix_pilot_team_tasks_scope ON pilot_team_tasks(workspace_id,status,assignee,due_on);
CREATE TABLE IF NOT EXISTS pilot_team_events (
    workspace_id varchar(36) NOT NULL,
    task_id varchar(36) NOT NULL,
    revision integer NOT NULL,
    actor varchar(36) NOT NULL REFERENCES pilot_users(id),
    created integer NOT NULL,
    action varchar(16) NOT NULL,
    note text NOT NULL,
    minutes integer NOT NULL,
    work_date varchar(10),
    snapshot text NOT NULL,
    PRIMARY KEY (workspace_id,task_id,revision),
    FOREIGN KEY (workspace_id,task_id) REFERENCES pilot_team_tasks(workspace_id,id)
);
COMMIT;
