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
ALTER TABLE users ADD COLUMN IF NOT EXISTS can_start_project boolean NOT NULL DEFAULT false;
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
CREATE UNIQUE INDEX IF NOT EXISTS bug_registration_once ON bug_history (bug_id)
    WHERE action = 'Регистрация';

-- Для старых багов известны автор и время регистрации.
INSERT INTO bug_history (bug_id, author_id, action, created_at)
SELECT b.id, b.reporter_id, 'Регистрация', b.created_at FROM bugs b
WHERE NOT EXISTS (
    SELECT 1 FROM bug_history h WHERE h.bug_id = b.id AND h.action = 'Регистрация'
)
ON CONFLICT DO NOTHING;
