from . import db


def check(conn, config) -> dict:
    return {
        "database": conn.execute("PRAGMA quick_check").fetchone()[0] == "ok",
        "schema": db.version(conn) == len(db.MIGRATIONS),
        **{key: value is not None for key, value in config.chats.items()},
    }


def report(result) -> str:
    return "\n".join(f"{'✅' if ok else '❌'} {name}" for name, ok in result.items())
