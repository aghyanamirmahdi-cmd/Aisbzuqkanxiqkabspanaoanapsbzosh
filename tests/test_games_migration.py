import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_games_revision_upgrades_sqlite_from_current_head(tmp_path):
    root = Path(__file__).resolve().parents[1]
    database = tmp_path / 'games_migration.db'
    connection = sqlite3.connect(database)
    connection.execute('CREATE TABLE users (id INTEGER PRIMARY KEY)')
    connection.execute('CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)')
    connection.execute("INSERT INTO alembic_version(version_num) VALUES ('0013')")
    connection.commit()
    connection.close()

    env = os.environ.copy()
    env.update({
        'PYTHONPATH': str(root), 'APP_ENV': 'test', 'SECRET_KEY': 'm' * 40,
        'DATABASE_URL': f'sqlite:///{database}', 'RUN_MIGRATIONS': '0',
    })
    result = subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'],
                            cwd=root, env=env, text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stdout + '\n' + result.stderr

    connection = sqlite3.connect(database)
    try:
        assert connection.execute('SELECT version_num FROM alembic_version').fetchone()[0] == '0014'
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {'games', 'game_categories', 'game_access_grants', 'game_sessions',
                'game_statistics', 'game_favorites'} <= tables
        indexes = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert 'ix_games_visible_order' in indexes
    finally:
        connection.close()


def test_full_chain_upgrades_empty_sqlite(tmp_path):
    """دیتابیس کاملاً خالی: 0001 همهٔ جدول‌ها را می‌سازد و 0013/0014 باید بی‌خطا عبور کنند."""
    root = Path(__file__).resolve().parents[1]
    database = tmp_path / 'fresh.db'
    env = os.environ.copy()
    env.update({
        'PYTHONPATH': str(root), 'APP_ENV': 'test', 'SECRET_KEY': 'm' * 40,
        'DATABASE_URL': f'sqlite:///{database}', 'RUN_MIGRATIONS': '0',
    })
    result = subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'],
                            cwd=root, env=env, text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, result.stdout + '\n' + result.stderr
    connection = sqlite3.connect(database)
    try:
        assert connection.execute('SELECT version_num FROM alembic_version').fetchone()[0] == '0014'
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {'games', 'mp_vendor_profiles'} <= tables
    finally:
        connection.close()
