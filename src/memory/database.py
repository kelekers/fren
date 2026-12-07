import json
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path

WIB = timezone(timedelta(hours=7))
DB_PATH = Path("data/memory.db")


class MemoryDB:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self):
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS core_memory (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS daily_summaries (
                    date TEXT PRIMARY KEY,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS episodic_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    embedding TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS daily_state (
                    date TEXT PRIMARY KEY,
                    mood TEXT NOT NULL,
                    social_battery INTEGER NOT NULL,
                    daily_agenda TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS future_triggers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_desc TEXT NOT NULL,
                    trigger_at TEXT NOT NULL,
                    triggered INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
            """)

    def add_message(self, role: str, content: str):
        now = datetime.now(WIB).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (role, content, created_at) VALUES (?, ?, ?)",
                (role, content, now),
            )

    def get_recent_messages(self, limit: int = 30) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content FROM messages ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def get_messages_by_date(self, date_str: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, created_at FROM messages WHERE created_at LIKE ? ORDER BY id ASC",
                (f"{date_str}%",),
            ).fetchall()
        return [{"role": r["role"], "content": r["content"], "created_at": r["created_at"]} for r in rows]

    def get_last_message_info(self) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT role, content, created_at FROM messages ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if not row:
            return None
        return {"role": row["role"], "content": row["content"], "created_at": row["created_at"]}

    def get_core_memory(self) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM core_memory ORDER BY key ASC").fetchall()
        return {r["key"]: r["value"] for r in rows}

    def upsert_core_memory(self, key: str, value: str):
        now = datetime.now(WIB).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO core_memory (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key.strip().lower(), value.strip(), now),
            )

    def delete_core_memory(self, key: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM core_memory WHERE key = ?", (key.strip().lower(),))
            return cur.rowcount > 0

    def save_daily_summary(self, date_str: str, summary: str):
        now = datetime.now(WIB).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_summaries (date, summary, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(date) DO UPDATE SET summary = excluded.summary, created_at = excluded.created_at
                """,
                (date_str, summary.strip(), now),
            )

    def get_recent_summaries(self, limit: int = 5) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT date, summary FROM daily_summaries ORDER BY date DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"date": r["date"], "summary": r["summary"]} for r in reversed(rows)]

    def add_episodic_memory(self, text: str, embedding: list[float]):
        now = datetime.now(WIB).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO episodic_memories (text, embedding, created_at) VALUES (?, ?, ?)",
                (text, json.dumps(embedding), now),
            )

    def get_episodic_memories(self, skip_latest: int = 15) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, text, embedding, created_at FROM episodic_memories ORDER BY id DESC LIMIT -1 OFFSET ?",
                (skip_latest,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "text": r["text"],
                "embedding": json.loads(r["embedding"]),
                "created_at": r["created_at"][:10],
            }
            for r in rows
        ]

    # --- Daily Internal State ---
    def get_daily_state(self, date_str: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT date, mood, social_battery, daily_agenda FROM daily_state WHERE date = ?",
                (date_str,),
            ).fetchone()
        return dict(row) if row else None

    def save_daily_state(self, date_str: str, mood: str, social_battery: int, daily_agenda: str):
        now = datetime.now(WIB).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_state (date, mood, social_battery, daily_agenda, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(date) DO UPDATE SET
                    mood = excluded.mood,
                    social_battery = excluded.social_battery,
                    daily_agenda = excluded.daily_agenda
                """,
                (date_str, mood, social_battery, daily_agenda, now),
            )

    # --- Future Triggers ---
    def add_future_trigger(self, event_desc: str, trigger_at_iso: str):
        now = datetime.now(WIB).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO future_triggers (event_desc, trigger_at, triggered, created_at) VALUES (?, ?, 0, ?)",
                (event_desc.strip(), trigger_at_iso, now),
            )

    def get_due_triggers(self, now_iso: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, event_desc, trigger_at FROM future_triggers WHERE triggered = 0 AND trigger_at <= ? ORDER BY trigger_at ASC",
                (now_iso,),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_trigger_done(self, trigger_id: int):
        with self._connect() as conn:
            conn.execute("UPDATE future_triggers SET triggered = 1 WHERE id = ?", (trigger_id,))

    def get_pending_triggers(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, event_desc, trigger_at FROM future_triggers WHERE triggered = 0 ORDER BY trigger_at ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_stats(self) -> dict:
        with self._connect() as conn:
            msg_count = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            core_count = conn.execute("SELECT COUNT(*) FROM core_memory").fetchone()[0]
            diary_count = conn.execute("SELECT COUNT(*) FROM daily_summaries").fetchone()[0]
            rag_count = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
            trigger_count = conn.execute("SELECT COUNT(*) FROM future_triggers WHERE triggered = 0").fetchone()[0]

        size_kb = self.db_path.stat().st_size / 1024 if self.db_path.exists() else 0.0
        return {
            "messages": msg_count,
            "core_memory": core_count,
            "diaries": diary_count,
            "episodic_rag": rag_count,
            "pending_triggers": trigger_count,
            "db_size_kb": round(size_kb, 1),
        }

    def build_memory_context(self, retrieved_episodes: list[str] | None = None) -> str:
        parts = []

        core = self.get_core_memory()
        if core:
            facts_str = "\n".join(f"- {k}: {v}" for k, v in core.items())
            parts.append(f"Fakta penting tentang user yang kamu ingat:\n{facts_str}")

        summaries = self.get_recent_summaries(limit=5)
        if summaries:
            diary_str = "\n".join(f"- [{s['date']}] {s['summary']}" for s in summaries)
            parts.append(f"Catatan harian (diary) obrolan kalian beberapa hari terakhir:\n{diary_str}")

        if retrieved_episodes:
            ep_str = "\n".join(f"- {ep}" for ep in retrieved_episodes)
            parts.append(f"Ingatan obrolan lama yang relevan dengan topik sekarang:\n{ep_str}")

        return "\n\n".join(parts)

    def reset_all(self):
        """Hapus seluruh ingatan, diary, RAG, state harian, dan future triggers."""
        with self._connect() as conn:
            conn.executescript("""
                DELETE FROM messages;
                DELETE FROM core_memory;
                DELETE FROM daily_summaries;
                DELETE FROM episodic_memories;
                DELETE FROM daily_state;
                DELETE FROM future_triggers;
            """)
            conn.execute("VACUUM;")
