-- Data Genie Phase III database setup for source revision cb69080.
-- Run in a new data directory containing an empty databases/ subdirectory.
-- sqlite3 -bail data_genie_repository.sqlite3 < /path/to/DataGenie_setup.sql
-- Creates the application repository and a registered synthetic shop database.
-- Seeded account (loopback classroom setup only):
-- reviewer@example.com / DataGenie-ClassDemo-2026

PRAGMA foreign_keys = ON;
ATTACH DATABASE 'databases/course-shop.sqlite3' AS shop;
BEGIN IMMEDIATE;

-- Application schema from backend/repository.py, including startup migrations.
CREATE TABLE accounts (
    account_id INTEGER PRIMARY KEY,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    profile_photo TEXT,
    walkthrough_pending INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE browser_logins (
    token_hash TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    created_at INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE external_identities (
    provider TEXT NOT NULL CHECK(provider='microsoft'),
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    created_at INTEGER NOT NULL,
    PRIMARY KEY(provider,issuer,subject),
    UNIQUE(account_id,provider)
);

CREATE TABLE microsoft_auth_flows (
    browser_hash TEXT PRIMARY KEY,
    state_hash TEXT,
    payload_json TEXT NOT NULL,
    intent TEXT NOT NULL CHECK(intent IN ('signin','link_grant','link')),
    account_id INTEGER REFERENCES accounts(account_id),
    login_hash TEXT,
    expires_at INTEGER NOT NULL
);

CREATE TABLE google_identities (
    provider TEXT NOT NULL CHECK(provider='google'),
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    created_at INTEGER NOT NULL,
    PRIMARY KEY(provider,issuer,subject),
    UNIQUE(account_id,provider)
);

CREATE TABLE google_auth_flows (
    browser_hash TEXT PRIMARY KEY,
    state_hash TEXT,
    payload_json TEXT NOT NULL,
    intent TEXT NOT NULL CHECK(intent IN ('signin','link_grant','link')),
    account_id INTEGER REFERENCES accounts(account_id),
    login_hash TEXT,
    expires_at INTEGER NOT NULL
);

CREATE TABLE login_attempts (
    attempt_key TEXT PRIMARY KEY,
    started_at INTEGER NOT NULL,
    failures INTEGER NOT NULL
);

CREATE TABLE auth_rate_limits (
    bucket_key TEXT PRIMARY KEY,
    started_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL
);

CREATE TABLE users (
    user_id INTEGER PRIMARY KEY,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    email TEXT NOT NULL COLLATE NOCASE UNIQUE
);

CREATE TABLE databases (
    database_id INTEGER PRIMARY KEY,
    database_name TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    connection_id TEXT
);

CREATE TABLE external_connections (
    connection_id TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    provider TEXT NOT NULL CHECK(provider='postgresql'),
    encrypted_config TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    database_id INTEGER NOT NULL REFERENCES databases(database_id),
    started_at TEXT NOT NULL,
    ended_at TEXT
, account_id INTEGER REFERENCES accounts(account_id), conversation_after INTEGER NOT NULL DEFAULT 0);

CREATE TABLE workspaces (
    workspace_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('personal','team')),
    owner_account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    created_at INTEGER NOT NULL,
    archived_at INTEGER
);

CREATE UNIQUE INDEX workspace_personal_owner
    ON workspaces(owner_account_id) WHERE kind='personal';

CREATE TABLE workspace_members (
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id) ON DELETE CASCADE,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    role TEXT NOT NULL CHECK(role IN ('owner','member','viewer')),
    joined_at INTEGER NOT NULL,
    PRIMARY KEY(workspace_id,account_id)
);

CREATE INDEX workspace_member_account ON workspace_members(account_id,workspace_id);

CREATE TABLE workspace_databases (
    database_id INTEGER PRIMARY KEY REFERENCES databases(database_id),
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    owner_account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    attached_at INTEGER NOT NULL
);

CREATE INDEX workspace_database_workspace ON workspace_databases(workspace_id,database_id);

CREATE TABLE workspace_grants (
    workspace_id TEXT NOT NULL,
    account_id INTEGER NOT NULL,
    database_id INTEGER NOT NULL REFERENCES workspace_databases(database_id) ON DELETE CASCADE,
    can_read INTEGER NOT NULL DEFAULT 0 CHECK(can_read IN (0,1)),
    can_write INTEGER NOT NULL DEFAULT 0 CHECK(can_write IN (0,1)),
    can_delete INTEGER NOT NULL DEFAULT 0 CHECK(can_delete IN (0,1)),
    can_structure INTEGER NOT NULL DEFAULT 0 CHECK(can_structure IN (0,1)),
    can_export INTEGER NOT NULL DEFAULT 0 CHECK(can_export IN (0,1)),
    PRIMARY KEY(workspace_id,account_id,database_id),
    FOREIGN KEY(workspace_id,account_id) REFERENCES workspace_members(workspace_id,account_id) ON DELETE CASCADE
);

CREATE TABLE workspace_invitations (
    invitation_id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id) ON DELETE CASCADE,
    email TEXT NOT NULL COLLATE NOCASE,
    role TEXT NOT NULL CHECK(role IN ('member','viewer')),
    invited_by INTEGER NOT NULL REFERENCES accounts(account_id),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    accepted_at INTEGER,
    revoked_at INTEGER
);

CREATE INDEX workspace_invitation_email ON workspace_invitations(email,expires_at);

CREATE TABLE report_ai_budgets (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(account_id) ON DELETE CASCADE,
    started_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL
);

CREATE TABLE account_file_deletions (
    path TEXT PRIMARY KEY
);

CREATE TABLE ownership_transfers (
    transfer_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id) ON DELETE CASCADE,
    workspace_name TEXT NOT NULL,
    sender_account_id INTEGER NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    recipient_account_id INTEGER NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK(status IN ('pending','accepted','declined','cancelled')),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    decided_at INTEGER
);

CREATE TABLE signup_verifications (
    challenge_hash TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE google_signup_verifications (
    challenge_hash TEXT PRIMARY KEY REFERENCES signup_verifications(challenge_hash) ON DELETE CASCADE,
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL
);

CREATE TABLE password_resets (
    token_hash TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL UNIQUE REFERENCES accounts(account_id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);

CREATE UNIQUE INDEX ownership_transfer_pending ON ownership_transfers(workspace_id) WHERE status='pending';

CREATE TABLE workspace_reports (
    report_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id) ON DELETE CASCADE,
    author_id INTEGER NOT NULL REFERENCES accounts(account_id),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    published INTEGER NOT NULL DEFAULT 0 CHECK(published IN (0,1)),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE report_collaboration (
    report_id TEXT PRIMARY KEY REFERENCES workspace_reports(report_id) ON DELETE CASCADE,
    base_version INTEGER NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL,
    body TEXT NOT NULL
);

CREATE TABLE report_edit_operations (
    report_id TEXT NOT NULL REFERENCES report_collaboration(report_id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    operation_id TEXT NOT NULL,
    field TEXT NOT NULL CHECK(field IN ('title','body')),
    operation_json TEXT NOT NULL,
    old_length INTEGER NOT NULL,
    PRIMARY KEY(report_id,revision),
    UNIQUE(report_id,operation_id)
);

CREATE TABLE report_live_editors (
    report_id TEXT NOT NULL REFERENCES report_collaboration(report_id) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    last_seen INTEGER NOT NULL,
    PRIMARY KEY(report_id,client_id)
);

CREATE TABLE agent_tokens (
    token_id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    account_id INTEGER NOT NULL REFERENCES accounts(account_id),
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    scopes_json TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    last_used INTEGER,
    revoked_at INTEGER
);

CREATE INDEX agent_token_account ON agent_tokens(account_id);

CREATE TABLE oauth_clients (
    client_id TEXT PRIMARY KEY,
    encrypted_json TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE oauth_flows (
    flow_hash TEXT PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES oauth_clients(client_id),
    params_json TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE oauth_codes (
    code_hash TEXT PRIMARY KEY,
    token_id TEXT NOT NULL REFERENCES agent_tokens(token_id) ON DELETE CASCADE,
    client_id TEXT NOT NULL REFERENCES oauth_clients(client_id),
    params_json TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE oauth_tokens (
    token_hash TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('access','refresh')),
    token_id TEXT NOT NULL REFERENCES agent_tokens(token_id) ON DELETE CASCADE,
    client_id TEXT NOT NULL REFERENCES oauth_clients(client_id),
    scopes_json TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE agent_sessions (
    token_id TEXT NOT NULL REFERENCES agent_tokens(token_id) ON DELETE CASCADE,
    database_id INTEGER NOT NULL REFERENCES databases(database_id),
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    PRIMARY KEY(token_id,database_id)
);

CREATE TABLE agent_action_results (
    token_id TEXT NOT NULL REFERENCES agent_tokens(token_id) ON DELETE CASCADE,
    request_key TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(token_id,request_key)
);

CREATE TABLE schema_tables (
    table_id INTEGER PRIMARY KEY,
    database_id INTEGER NOT NULL REFERENCES databases(database_id),
    table_name TEXT NOT NULL,
    is_dropped INTEGER NOT NULL DEFAULT 0 CHECK(is_dropped IN (0,1)),
    schema_sql TEXT,
    dropped_at TEXT
);

CREATE UNIQUE INDEX active_table_name
    ON schema_tables(database_id,table_name COLLATE NOCASE) WHERE is_dropped=0;

CREATE TABLE schema_columns (
    table_id INTEGER NOT NULL REFERENCES schema_tables(table_id),
    column_name TEXT NOT NULL,
    data_type TEXT NOT NULL,
    default_value TEXT,
    primary_key_position INTEGER NOT NULL DEFAULT 0,
    is_dropped INTEGER NOT NULL DEFAULT 0 CHECK(is_dropped IN (0,1)),
    PRIMARY KEY(table_id,column_name)
);

CREATE TABLE column_constraints (
    table_id INTEGER NOT NULL,
    column_name TEXT NOT NULL,
    constraint_type TEXT NOT NULL,
    definition TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(table_id,column_name,constraint_type,definition),
    FOREIGN KEY(table_id,column_name) REFERENCES schema_columns(table_id,column_name)
);

CREATE TABLE column_references (
    table_id INTEGER NOT NULL,
    column_name TEXT NOT NULL,
    foreign_key_id INTEGER NOT NULL,
    sequence INTEGER NOT NULL DEFAULT 0,
    referenced_table_id INTEGER REFERENCES schema_tables(table_id),
    referenced_table_name TEXT NOT NULL,
    referenced_column_name TEXT,
    on_update TEXT NOT NULL,
    on_delete TEXT NOT NULL,
    PRIMARY KEY(table_id,column_name,foreign_key_id,sequence),
    FOREIGN KEY(table_id,column_name) REFERENCES schema_columns(table_id,column_name),
    FOREIGN KEY(referenced_table_id,referenced_column_name)
        REFERENCES schema_columns(table_id,column_name)
);

CREATE TABLE requests (
    request_id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    request_text TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','confirmed','declined','executed','rejected')),
    error TEXT,
    clarification_json TEXT
);

CREATE TABLE sql_commands (
    command_id INTEGER PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES requests(request_id),
    sql_text TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    presentation_json TEXT,
    kind TEXT NOT NULL CHECK(kind IN ('DDL','DML','SELECT')),
    operation TEXT NOT NULL,
    requires_confirmation INTEGER NOT NULL CHECK(requires_confirmation IN (0,1)),
    confirmation_token TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','running','executed','declined','failed')),
    error TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT
);

CREATE TABLE ddl_commands (
    command_id INTEGER PRIMARY KEY REFERENCES sql_commands(command_id),
    ddl_operation TEXT NOT NULL
);

CREATE TABLE dml_commands (
    command_id INTEGER PRIMARY KEY REFERENCES sql_commands(command_id),
    dml_operation TEXT NOT NULL,
    rows_affected INTEGER
);

CREATE TABLE select_commands (
    command_id INTEGER PRIMARY KEY REFERENCES sql_commands(command_id),
    has_aggregation INTEGER NOT NULL CHECK(has_aggregation IN (0,1))
);

CREATE TABLE command_targets (
    command_id INTEGER NOT NULL REFERENCES sql_commands(command_id),
    table_name TEXT NOT NULL,
    table_id INTEGER REFERENCES schema_tables(table_id),
    access_type TEXT NOT NULL CHECK(access_type IN ('read','write','define')),
    PRIMARY KEY(command_id,table_name,access_type)
);

CREATE TABLE results (
    result_id INTEGER PRIMARY KEY,
    command_id INTEGER NOT NULL UNIQUE REFERENCES sql_commands(command_id),
    created_at TEXT NOT NULL,
    result_type TEXT NOT NULL CHECK(result_type IN ('table','summary','message')),
    output_text TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE INDEX requests_session ON requests(session_id,request_id);

CREATE INDEX commands_request ON sql_commands(request_id,command_id);

CREATE TRIGGER ddl_kind BEFORE INSERT ON ddl_commands
WHEN (SELECT kind FROM sql_commands WHERE command_id=NEW.command_id) != 'DDL'
BEGIN SELECT RAISE(ABORT,'DDL subtype mismatch'); END;

CREATE TRIGGER dml_kind BEFORE INSERT ON dml_commands
WHEN (SELECT kind FROM sql_commands WHERE command_id=NEW.command_id) != 'DML'
BEGIN SELECT RAISE(ABORT,'DML subtype mismatch'); END;

CREATE TRIGGER select_kind BEFORE INSERT ON select_commands
WHEN (SELECT kind FROM sql_commands WHERE command_id=NEW.command_id) != 'SELECT'
BEGIN SELECT RAISE(ABORT,'SELECT subtype mismatch'); END;

CREATE INDEX sessions_account ON sessions(account_id,started_at);

-- Create a classroom-only account and its personal workspace.
INSERT INTO accounts(account_id, first_name, last_name, email, password_hash, created_at)
VALUES (1, 'Course', 'Reviewer', 'reviewer@example.com',
        'pbkdf2_sha256$600000$454587ca98b4ac7ef55eda18032dbb8d$8c8ae8f1de974a88da5f1623064784a0f2eef5bfee80fd5878ea738541150328', unixepoch());

INSERT INTO workspaces(workspace_id, name, kind, owner_account_id, created_at)
VALUES ('phase3-personal', 'Personal workspace', 'personal', 1, unixepoch());

INSERT INTO workspace_members(workspace_id, account_id, role, joined_at)
VALUES ('phase3-personal', 1, 'owner', unixepoch());

-- The course shop uses the same table and column names as Data Genie's built-in shop.
CREATE TABLE shop.customers (
    customer_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT UNIQUE,
    state TEXT
);
CREATE TABLE shop.products (
    product_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT,
    price REAL NOT NULL
);
CREATE TABLE shop.sales (
    sale_id INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers(customer_id),
    product_id INTEGER REFERENCES products(product_id),
    sale_date TEXT,
    amount REAL NOT NULL
);
CREATE INDEX shop.customers_state ON customers(state);
CREATE INDEX shop.sales_customer_id ON sales(customer_id);
CREATE INDEX shop.sales_product_id ON sales(product_id);
CREATE INDEX shop.sales_sale_date ON sales(sale_date);

INSERT INTO shop.customers(customer_id, name, email, state) VALUES
    (1, 'Ana Brooks', 'ana.brooks@example.com', 'Illinois'),
    (2, 'Jon Reyes', 'jon.reyes@example.com', 'Missouri'),
    (3, 'Priya Nair', 'priya.nair@example.com', 'Missouri'),
    (4, 'Tom Whitaker', 'tom.whitaker@example.com', 'Missouri'),
    (5, 'Avery Chen', 'avery.chen@example.com', 'Iowa'),
    (6, 'Sam Patel', 'sam.patel@example.com', 'Kansas'),
    (7, 'Leah Park', 'leah.park@example.com', 'Iowa'),
    (8, 'Riley Woods', 'riley.woods@example.com', 'Nebraska'),
    (9, 'Noah Reed', 'noah.reed@example.com', 'Colorado'),
    (10, 'Maya Torres', 'maya.torres@example.com', 'Illinois'),
    (11, 'Jayden Wilson', 'jayden.wilson@example.com', 'Missouri'),
    (12, 'Iris Nguyen', 'iris.nguyen@example.com', 'Wisconsin'),
    (13, 'Mateo Garcia', 'mateo.garcia@example.com', 'Kansas'),
    (14, 'Eli Young', 'eli.young@example.com', 'Iowa'),
    (15, 'Lila Bell', 'lila.bell@example.com', 'Colorado'),
    (16, 'Sasha Bennett', 'sasha.bennett@example.com', 'Nebraska'),
    (17, 'Evan Price', 'evan.price@example.com', 'Missouri'),
    (18, 'Zoe Lin', 'zoe.lin@example.com', 'Wisconsin'),
    (19, 'Amir Hassan', 'amir.hassan@example.com', 'Illinois'),
    (20, 'June Carter', 'june.carter@example.com', 'Kansas'),
    (21, 'Luis Ortiz', 'luis.ortiz@example.com', 'Minnesota'),
    (22, 'Nina Cole', 'nina.cole@example.com', 'Missouri'),
    (23, 'Owen Gray', 'owen.gray@example.com', 'Minnesota'),
    (24, 'Amara James', 'amara.james@example.com', 'Iowa');

INSERT INTO shop.products(product_id, name, category, price) VALUES
    (1, 'Trail pack', 'Outdoor', 61.40),
    (2, 'Mixing bowl', 'Kitchen', 48.75),
    (3, 'Desk organizer', 'Office', 37.20),
    (4, 'Building blocks', 'Toys', 22.90),
    (5, 'Insulated bottle', 'Outdoor', 29.95),
    (6, 'Measuring cup', 'Kitchen', 12.50),
    (7, 'Notebook set', 'Office', 15.25),
    (8, 'Puzzle', 'Toys', 19.50),
    (9, 'Camping lantern', 'Outdoor', 43.00),
    (10, 'Coffee press', 'Kitchen', 32.00),
    (11, 'Desk lamp', 'Office', 55.00),
    (12, 'Wooden train', 'Toys', 34.50);

-- Deterministic purchases across 12 months, with varying sale amounts.
WITH RECURSIVE sale_numbers(n) AS (
    SELECT 0
    UNION ALL
    SELECT n + 1 FROM sale_numbers WHERE n < 95
)
INSERT INTO shop.sales(sale_id, customer_id, product_id, sale_date, amount)
SELECT n + 1,
       1 + ((n * 7 + 1) % 24),
       p.product_id,
       printf('2026-%02d-%02d', n / 8 + 1, (n * 3) % 27 + 1),
       ROUND(p.price * (1.0 - (n % 4) * 0.05), 2)
FROM sale_numbers
JOIN shop.products AS p ON p.product_id = 1 + ((n * 5 + n / 12) % 12);

-- Use the absolute path resolved by SQLite so the setup is portable.
INSERT INTO databases(database_id, database_name, path)
SELECT 1, 'Course Shop', file FROM pragma_database_list WHERE name = 'shop';

INSERT INTO workspace_databases(database_id, workspace_id, owner_account_id, attached_at)
VALUES (1, 'phase3-personal', 1, unixepoch());

-- Record an ended starter session so the seeded database is in Recent databases.
INSERT INTO users(user_id, first_name, last_name, email)
SELECT 1, first_name, last_name, email FROM accounts WHERE account_id = 1;

INSERT INTO sessions(session_id, user_id, database_id, started_at, ended_at, account_id)
VALUES ('phase3-course-shop', 1, 1, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), 1);

COMMIT;
DETACH DATABASE shop;
