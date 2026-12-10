"""Перенос новых фишек вместе с чатом: настройки модерации, предупреждения, журнал, белый список и разрешения,
стоп-слова, должники, топы, счётчики ФК.

migrate: группа стала супергруппой (новый ID), данные просто переезжают.
copy: владелец переносит всё из старого чата в новый (/settings → Перенос): копируем, ничего не удваивая."""

from bot import db

MOVE_TABLES = ("mod_settings", "mod_warns", "mod_actions", "mod_people", "mod_strikes", "mod_words", "debts", "tops",
               "lobby_games", "fc_buckets", "fc_total")


async def migrate(old_id: int, new_id: int) -> None:
    from bot.moderation import store
    store.forget()
    for table in MOVE_TABLES:
        await db.conn().execute(f"UPDATE OR IGNORE {table} SET chat_id = ? WHERE chat_id = ?", (new_id, old_id))


async def copy(src: int, dst: int) -> None:
    from bot.moderation import store
    store.forget()
    c = db.conn()
    await c.execute("INSERT OR IGNORE INTO mod_settings (chat_id, data) SELECT ?, data FROM mod_settings "
                    "WHERE chat_id = ?", (dst, src))
    await c.execute("INSERT INTO mod_warns (chat_id, user_id, by_id, reason, ts, active) "
                    "SELECT ?, user_id, by_id, reason, ts, active FROM mod_warns w WHERE chat_id = ? AND active = 1 "
                    "AND NOT EXISTS (SELECT 1 FROM mod_warns d WHERE d.chat_id = ? AND d.user_id = w.user_id "
                    "AND d.ts = w.ts)", (dst, src, dst))
    await c.execute("INSERT INTO mod_actions (chat_id, user_id, by_id, kind, until, reason, ts) "
                    "SELECT ?, user_id, by_id, kind, until, reason, ts FROM mod_actions a WHERE chat_id = ? "
                    "AND NOT EXISTS (SELECT 1 FROM mod_actions d WHERE d.chat_id = ? AND d.ts = a.ts "
                    "AND d.user_id = a.user_id)", (dst, src, dst))
    for table, cols in (("mod_people", "user_id, kind, by_id, ts"), ("mod_words", "word"),
                        ("tops", "user_id, name, by_id, ts")):
        await c.execute(f"INSERT OR IGNORE INTO {table} (chat_id, {cols}) SELECT ?, {cols} FROM {table} "
                        f"WHERE chat_id = ?", (dst, src))
    await c.execute("INSERT INTO debts (chat_id, user_id, name, what, by_id, ts, closed) "
                    "SELECT ?, user_id, name, what, by_id, ts, closed FROM debts s WHERE chat_id = ? "
                    "AND NOT EXISTS (SELECT 1 FROM debts d WHERE d.chat_id = ? AND d.user_id = s.user_id "
                    "AND d.ts = s.ts)", (dst, src, dst))
    await c.execute("INSERT INTO fc_total (chat_id, user_id, n) SELECT ?, user_id, n FROM fc_total WHERE chat_id = ? "
                    "ON CONFLICT(chat_id, user_id) DO UPDATE SET n = MAX(n, excluded.n)", (dst, src))
    await c.execute("INSERT INTO fc_buckets (chat_id, user_id, bucket, n) SELECT ?, user_id, bucket, n FROM fc_buckets "
                    "WHERE chat_id = ? ON CONFLICT(chat_id, user_id, bucket) DO UPDATE SET n = MAX(n, excluded.n)",
                    (dst, src))
