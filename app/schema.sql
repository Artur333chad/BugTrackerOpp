CREATE TABLE IF NOT EXISTS users (
    id serial PRIMARY KEY,
    display_name text NOT NULL,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash text PRIMARY KEY,
    user_id integer NOT NULL REFERENCES users,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '7 days'
);
CREATE TABLE IF NOT EXISTS projects (
    id serial PRIMARY KEY,
    name text NOT NULL,
    description text NOT NULL,
    current_version text NOT NULL,
    repository_url text NOT NULL,
    next_number integer NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS project_members (
    project_id integer REFERENCES projects,
    user_id integer REFERENCES users,
    role text NOT NULL,
    PRIMARY KEY (project_id, user_id)
);
CREATE TABLE IF NOT EXISTS bugs (
    id serial PRIMARY KEY,
    project_id integer NOT NULL,
    reporter_id integer NOT NULL,
    number integer NOT NULL,
    title text NOT NULL,
    description text NOT NULL,
    steps text NOT NULL,
    expected text NOT NULL,
    actual text NOT NULL,
    version text NOT NULL,
    priority text NOT NULL,
    environment text NOT NULL,
    status text NOT NULL DEFAULT 'Новый',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, number),
    FOREIGN KEY (project_id, reporter_id) REFERENCES project_members
);
CREATE TABLE IF NOT EXISTS attachments (
    id serial PRIMARY KEY,
    bug_id integer NOT NULL REFERENCES bugs,
    filename text NOT NULL,
    content bytea NOT NULL
);

CREATE TABLE IF NOT EXISTS bug_history (
    id serial PRIMARY KEY,
    bug_id integer NOT NULL REFERENCES bugs,
    author_id integer NOT NULL REFERENCES users,
    action text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    initial_values jsonb
);
ALTER TABLE bug_history ADD COLUMN IF NOT EXISTS reason text;

CREATE UNIQUE INDEX IF NOT EXISTS bug_registration_once ON bug_history (bug_id)
    WHERE action = 'Регистрация';

ALTER TABLE bug_history ADD COLUMN IF NOT EXISTS project_id integer;

-- Для старых багов известны автор и время регистрации.
INSERT INTO bug_history (bug_id, author_id, action, created_at, project_id)
SELECT b.id, b.reporter_id, 'Регистрация', b.created_at, b.project_id FROM bugs b
WHERE NOT EXISTS (
    SELECT 1 FROM bug_history h WHERE h.bug_id = b.id AND h.action = 'Регистрация'
)
ON CONFLICT DO NOTHING;
ALTER TABLE project_members ADD COLUMN IF NOT EXISTS active boolean NOT NULL DEFAULT true;
ALTER TABLE bugs ADD COLUMN IF NOT EXISTS revision integer NOT NULL DEFAULT 0;
CREATE UNIQUE INDEX IF NOT EXISTS bugs_project_key ON bugs(id, project_id);

CREATE TABLE IF NOT EXISTS fix_plans (
    bug_id integer PRIMARY KEY,
    project_id integer NOT NULL,
    assignee_id integer NOT NULL,
    priority text NOT NULL,
    start_date date NOT NULL,
    deadline date NOT NULL CHECK (deadline >= start_date),
    rationale text NOT NULL,
    FOREIGN KEY (bug_id, project_id) REFERENCES bugs(id, project_id),
    FOREIGN KEY (project_id, assignee_id) REFERENCES project_members
);
CREATE TABLE IF NOT EXISTS fix_attempts (
    id serial PRIMARY KEY,
    bug_id integer NOT NULL,
    project_id integer NOT NULL,
    developer_id integer NOT NULL,
    summary text NOT NULL,
    release text NOT NULL,
    commit_url text NOT NULL,
    comment text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, project_id),
    FOREIGN KEY (bug_id, project_id) REFERENCES bugs(id, project_id),
    FOREIGN KEY (project_id, developer_id) REFERENCES project_members
);
CREATE TABLE IF NOT EXISTS verifications (
    attempt_id integer PRIMARY KEY,
    project_id integer NOT NULL,
    tester_id integer NOT NULL,
    version text NOT NULL,
    result text NOT NULL,
    passed boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (attempt_id, project_id) REFERENCES fix_attempts(id, project_id),
    FOREIGN KEY (project_id, tester_id) REFERENCES project_members
);
UPDATE bug_history h SET project_id=b.project_id FROM bugs b WHERE b.id=h.bug_id AND h.project_id IS NULL;
ALTER TABLE bug_history ALTER COLUMN project_id SET NOT NULL;
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conname='history_member_fk' AND conrelid='bug_history'::regclass) THEN
        ALTER TABLE bug_history ADD CONSTRAINT history_member_fk FOREIGN KEY(project_id, author_id) REFERENCES project_members;
        ALTER TABLE bug_history ADD CONSTRAINT history_bug_fk FOREIGN KEY(bug_id, project_id) REFERENCES bugs(id, project_id);
    END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS history_bug_key ON bug_history(id, bug_id);
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS event_id integer;
UPDATE attachments a SET event_id=h.id FROM bug_history h
WHERE h.bug_id=a.bug_id AND h.action='Регистрация' AND a.event_id IS NULL;
ALTER TABLE attachments ALTER COLUMN event_id SET NOT NULL;
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conname='attachment_event_fk' AND conrelid='attachments'::regclass) THEN
        ALTER TABLE attachments ADD CONSTRAINT attachment_event_fk FOREIGN KEY(event_id,bug_id) REFERENCES bug_history(id,bug_id);
    END IF;
END $$;


-- Исторический исполнитель остаётся участником того же проекта даже после исключения.
-- Теперь автора истории контролирует составной history_member_fk.
ALTER TABLE bug_history DROP CONSTRAINT IF EXISTS bug_history_author_id_fkey;
