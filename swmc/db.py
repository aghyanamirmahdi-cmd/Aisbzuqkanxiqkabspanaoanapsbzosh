"""SQLite با Migration نسخه‌دار. جدول‌های کاتالوگ در Stage 2 اضافه می‌شوند."""
import os
import sqlite3

MIGRATIONS = [
    ["CREATE TABLE users (user_id INTEGER PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP)"],
    [
        """CREATE TABLE nodes (id INTEGER PRIMARY KEY, uuid TEXT UNIQUE NOT NULL,
           parent_id INTEGER REFERENCES nodes(id), title TEXT NOT NULL, deleted_at TEXT)""",
        """CREATE TABLE resources (id INTEGER PRIMARY KEY, uuid TEXT UNIQUE NOT NULL,
           node_id INTEGER NOT NULL REFERENCES nodes(id), title TEXT NOT NULL, file_name TEXT NOT NULL,
           mime_type TEXT, size_bytes INTEGER, sha256 TEXT, source_chat_id INTEGER, source_message_id INTEGER,
           rights_status TEXT NOT NULL DEFAULT 'unknown' CHECK (rights_status IN
             ('unknown','public_domain','open_license','permission_granted','licensed_restricted',
              'user_upload_authorized','prohibited')),
           publish_status TEXT NOT NULL DEFAULT 'draft' CHECK (publish_status IN
             ('draft','review','published','restricted','withdrawn')),
           deleted_at TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX ix_resources_node ON resources(node_id)",
        "CREATE INDEX ix_resources_sha ON resources(sha256)",
        """CREATE TABLE archive_objects (resource_id INTEGER NOT NULL REFERENCES resources(id),
           role TEXT NOT NULL CHECK (role IN ('primary','backup')), chat_id INTEGER, message_id INTEGER,
           manifest_message_id INTEGER, status TEXT NOT NULL, verified_at TEXT, failure_reason TEXT,
           PRIMARY KEY (resource_id, role))""",
        """CREATE TABLE ingestion_jobs (id INTEGER PRIMARY KEY, idempotency_key TEXT UNIQUE NOT NULL,
           resource_id INTEGER REFERENCES resources(id), state TEXT NOT NULL, checkpoint TEXT,
           retry_count INTEGER NOT NULL DEFAULT 0, next_retry_at TEXT, error TEXT)""",
        "CREATE TABLE source_checkpoints (chat_id INTEGER PRIMARY KEY, last_message_id INTEGER NOT NULL)",
        """CREATE TABLE backup_runs (id INTEGER PRIMARY KEY, created_at TEXT, file_name TEXT, sha256 TEXT,
           chat_id INTEGER, message_id INTEGER, restore_result TEXT)""",
        "CREATE TABLE folder_admins (user_id INTEGER, node_id INTEGER REFERENCES nodes(id), PRIMARY KEY (user_id, node_id))",
        """CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, actor_id INTEGER NOT NULL, action TEXT NOT NULL,
           target_uuid TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
    ],
    ["""CREATE TABLE event_outbox (audit_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL, PRIMARY KEY (audit_id, chat_id))"""],
    ["ALTER TABLE resources ADD COLUMN premium INTEGER NOT NULL DEFAULT 0",
     "CREATE TABLE entitlements (user_id INTEGER PRIMARY KEY, expires_at REAL NOT NULL)"],
    ["""CREATE TABLE sources (id INTEGER PRIMARY KEY, ref TEXT UNIQUE NOT NULL,
        folder_id INTEGER NOT NULL REFERENCES nodes(id), backfill INTEGER NOT NULL DEFAULT 0,
        added_by INTEGER NOT NULL, error TEXT)"""],
    ["ALTER TABLE resources ADD COLUMN tags TEXT NOT NULL DEFAULT ''",
     "CREATE TABLE tag_rules (tag TEXT PRIMARY KEY, node_id INTEGER NOT NULL REFERENCES nodes(id))"],
    ["ALTER TABLE resources ADD COLUMN bare INTEGER NOT NULL DEFAULT 0"],
    ["ALTER TABLE resources ADD COLUMN keywords TEXT NOT NULL DEFAULT ''"],
    ["CREATE TABLE synonyms (term TEXT PRIMARY KEY, concept TEXT NOT NULL)"],
    [  # FTS5: تریگرها فقط منبع تغییرکرده را علامت می‌زنند؛ متن را search.refresh می‌سازد
        "CREATE VIRTUAL TABLE search_fts USING fts5(title, name, body, concepts)",
        "CREATE TABLE search_dirty (resource_id INTEGER PRIMARY KEY)",
        "CREATE TABLE search_meta (lexicon TEXT NOT NULL)",
        """CREATE TRIGGER tr_search_add AFTER INSERT ON resources BEGIN
           INSERT OR IGNORE INTO search_dirty VALUES(new.id); END""",
        """CREATE TRIGGER tr_search_change AFTER UPDATE OF title,file_name,tags,keywords ON resources BEGIN
           INSERT OR IGNORE INTO search_dirty VALUES(new.id); END""",
        """CREATE TRIGGER tr_search_syn_add AFTER INSERT ON synonyms BEGIN
           INSERT OR IGNORE INTO search_dirty SELECT id FROM resources; END""",
        """CREATE TRIGGER tr_search_syn_del AFTER DELETE ON synonyms BEGIN
           INSERT OR IGNORE INTO search_dirty SELECT id FROM resources; END""",
        "INSERT INTO search_dirty SELECT id FROM resources",
    ],
    ["CREATE TABLE previews (resource_id INTEGER PRIMARY KEY, total INTEGER NOT NULL, file_ids TEXT NOT NULL)"],
    ["""CREATE TABLE api_clients (id INTEGER PRIMARY KEY, name TEXT NOT NULL, key_hash TEXT UNIQUE NOT NULL,
        scopes TEXT NOT NULL, revoked_at TEXT)"""],
    [  # Stage 6 تا 13: متادیتا، حقوق، امکانات کاربر، اشتراک، سلامت
        "ALTER TABLE resources ADD COLUMN author TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE resources ADD COLUMN university TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE resources ADD COLUMN year TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE resources ADD COLUMN language TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE resources ADD COLUMN resource_type TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE resources ADD COLUMN supersedes_uuid TEXT NOT NULL DEFAULT ''",
        """CREATE TABLE rights_records (id INTEGER PRIMARY KEY, resource_uuid TEXT NOT NULL, origin TEXT NOT NULL,
           may_distribute INTEGER NOT NULL, expires_on TEXT NOT NULL DEFAULT '',
           created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX ix_rights_resource ON rights_records(resource_uuid)",
        "CREATE TABLE favorites (user_id INTEGER, resource_id INTEGER REFERENCES resources(id), "
        "PRIMARY KEY (user_id, resource_id))",
        "CREATE TABLE deliveries (user_id INTEGER, resource_id INTEGER, at REAL NOT NULL)",
        "CREATE INDEX ix_deliveries ON deliveries(user_id, at)",
        """CREATE TABLE reports (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, resource_id INTEGER,
           kind TEXT NOT NULL CHECK (kind IN ('problem','request','takedown')), body TEXT NOT NULL,
           status TEXT NOT NULL DEFAULT 'open', created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE TABLE plans (code TEXT PRIMARY KEY, days INTEGER NOT NULL, price INTEGER NOT NULL, "
        "title TEXT NOT NULL)",
        """CREATE TABLE payments (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, plan TEXT NOT NULL,
           days INTEGER NOT NULL, amount INTEGER NOT NULL, provider TEXT NOT NULL, external_id TEXT UNIQUE,
           status TEXT NOT NULL CHECK (status IN ('pending','paid','failed','refunded','unknown')),
           created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        "CREATE TABLE checks (resource_id INTEGER PRIMARY KEY, result TEXT, checked_at TEXT)",
        "CREATE TABLE skips (source_id INTEGER, message_id INTEGER, reason TEXT NOT NULL, "
        "PRIMARY KEY (source_id, message_id))",
        "ALTER TABLE sources ADD COLUMN paused INTEGER NOT NULL DEFAULT 0",
        """CREATE TRIGGER tr_search_meta AFTER UPDATE OF author,university ON resources BEGIN
           INSERT OR IGNORE INTO search_dirty VALUES(new.id); END""",
    ],
    ["CREATE TABLE voice_jobs (resource_id INTEGER PRIMARY KEY, status TEXT NOT NULL, tries INTEGER NOT NULL, "
     "next_at REAL NOT NULL, note TEXT NOT NULL, updated_at REAL NOT NULL)"],
    ["ALTER TABLE sources ADD COLUMN university TEXT NOT NULL DEFAULT ''",
     "ALTER TABLE sources ADD COLUMN chat_id INTEGER",
     "CREATE TABLE enrich (resource_id INTEGER PRIMARY KEY, version INTEGER NOT NULL, status TEXT NOT NULL, "
     "tries INTEGER NOT NULL, next_at REAL NOT NULL, subject TEXT NOT NULL, share REAL NOT NULL, "
     "teacher TEXT NOT NULL, session INTEGER, note TEXT NOT NULL, updated_at REAL NOT NULL)",
     "CREATE TABLE preview_archive (resource_id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, "
     "total INTEGER NOT NULL, message_ids TEXT NOT NULL)"],
    ["ALTER TABLE resources ADD COLUMN recheck INTEGER NOT NULL DEFAULT 0"],
    ["ALTER TABLE users ADD COLUMN release TEXT NOT NULL DEFAULT ''"],
    ["CREATE TABLE modules (name TEXT PRIMARY KEY, enabled INTEGER NOT NULL, updated_at REAL NOT NULL)"],
    ["CREATE TABLE assistant_chats (chat_id INTEGER PRIMARY KEY, identity TEXT NOT NULL, enabled INTEGER NOT NULL)",
     "CREATE TABLE assistant_sent (chat_id INTEGER NOT NULL, reply_to INTEGER NOT NULL, message_id INTEGER, "
     "sent_at REAL NOT NULL, PRIMARY KEY (chat_id, reply_to))"],
    ["CREATE TABLE assistant_pending (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, "
     "reply_to INTEGER NOT NULL, draft TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, "
     "UNIQUE (chat_id, reply_to))"],
    ["CREATE TABLE assistant_style (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL UNIQUE)"],
    ["CREATE TABLE lessons (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT NOT NULL, "
     "question TEXT NOT NULL, version INTEGER NOT NULL, active INTEGER NOT NULL)",
     "CREATE TABLE colleagues (user_id INTEGER PRIMARY KEY)",
     "CREATE TABLE progress (user_id INTEGER NOT NULL, lesson_id INTEGER NOT NULL, status TEXT NOT NULL, "
     "stamp INTEGER NOT NULL, PRIMARY KEY (user_id, lesson_id))"],
    ["CREATE TABLE assistant_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
     "CREATE TABLE assistant_auto (chat_id INTEGER PRIMARY KEY)"],
    ["CREATE TABLE assistant_history (chat_id INTEGER NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL, at REAL NOT NULL)",
     "CREATE TABLE assistant_knowledge (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT NOT NULL)"],
    ["CREATE TABLE group_learn (chat_id INTEGER PRIMARY KEY)",
     "CREATE TABLE group_optout (user_id INTEGER PRIMARY KEY)",
     "CREATE TABLE group_messages (chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, user_id INTEGER NOT NULL, "
     "name TEXT NOT NULL, text TEXT NOT NULL, reply_user INTEGER, at REAL NOT NULL, PRIMARY KEY (chat_id, message_id))",
     "CREATE INDEX ix_group_user ON group_messages(user_id)",
     "CREATE TABLE group_profiles (chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, "
     "profile TEXT NOT NULL, mark INTEGER NOT NULL, updated REAL NOT NULL, PRIMARY KEY (chat_id, user_id))"],
    ["CREATE TABLE assistant_reminders (id INTEGER PRIMARY KEY AUTOINCREMENT, due REAL NOT NULL, text TEXT NOT NULL, "
     "status TEXT NOT NULL)"],
    ["CREATE TABLE assistant_allow (chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, "
     "PRIMARY KEY (chat_id, user_id))",
     "CREATE TABLE assistant_people (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, mode TEXT NOT NULL)"],
    ["CREATE TABLE assistant_nicknames (nick TEXT PRIMARY KEY, chat_id INTEGER NOT NULL, name TEXT NOT NULL, "
     "kind TEXT NOT NULL)",
     "CREATE TABLE assistant_watches (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, value TEXT NOT NULL, "
     "name TEXT NOT NULL, UNIQUE (kind, value))"],
    ["ALTER TABLE assistant_reminders ADD COLUMN repeat TEXT NOT NULL DEFAULT ''",
     "CREATE TABLE assistant_followups (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, "
     "name TEXT NOT NULL, since REAL NOT NULL, due REAL NOT NULL, status TEXT NOT NULL)",
     "CREATE TABLE assistant_tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, "
     "chat_id INTEGER NOT NULL, name TEXT NOT NULL, due REAL, status TEXT NOT NULL)"],
]


def connect(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def version(conn) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn) -> int:
    current = version(conn)
    if current > len(MIGRATIONS):
        raise RuntimeError("دیتابیس از کد جدیدتر است")
    for number, statements in enumerate(MIGRATIONS[current:], current + 1):
        with conn:  # تغییر Schema و شمارهٔ نسخه اتمیک‌اند
            conn.execute("BEGIN")
            for sql in statements:
                conn.execute(sql)
            conn.execute(f"PRAGMA user_version={number}")
    return version(conn)
