package com.namma.agent.device

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import com.namma.agent.data.JsonCodec
import com.namma.agent.data.jsonOf
import com.namma.agent.data.obj
import kotlinx.serialization.json.JsonObject
import java.util.UUID

/**
 * The on-device agent's storage: chats, their turns, remembered facts, sub-agent
 * runs and settings, in one SQLite file in the app's private storage (Android's
 * own sandbox — other apps can't read it, and `allowBackup` is off).
 */
class DeviceDb(context: Context, name: String? = "device_agent.db") :
    SQLiteOpenHelper(context, name, null, 1) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE sessions(id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', created REAL, updated REAL, model TEXT NOT NULL DEFAULT '')")
        db.execSQL("CREATE TABLE turns(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, meta TEXT NOT NULL DEFAULT '{}', created REAL)")
        db.execSQL("CREATE INDEX turns_by_session ON turns(session_id, id)")
        db.execSQL("CREATE TABLE facts(id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL, created REAL)")
        db.execSQL("CREATE TABLE runs(id TEXT PRIMARY KEY, session_id TEXT, body TEXT NOT NULL, created REAL)")
        db.execSQL("CREATE TABLE kv(k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    private fun now() = System.currentTimeMillis() / 1000.0

    // ── sessions ───────────────────────────────────────────────────────────

    fun createSession(title: String = "", model: String = ""): String {
        val id = UUID.randomUUID().toString().replace("-", "").take(16)
        writableDatabase.insert("sessions", null, ContentValues().apply {
            put("id", id); put("title", title); put("created", now()); put("updated", now()); put("model", model)
        })
        return id
    }

    fun sessionExists(id: String): Boolean =
        readableDatabase.rawQuery("SELECT 1 FROM sessions WHERE id=?", arrayOf(id)).use { it.moveToFirst() }

    fun sessions(limit: Int = 200): List<JsonObject> =
        readableDatabase.rawQuery(
            "SELECT s.id, s.title, s.updated, s.model, (SELECT content FROM turns t WHERE t.session_id=s.id AND t.role='assistant' ORDER BY t.id DESC LIMIT 1) " +
                "FROM sessions s ORDER BY s.updated DESC LIMIT ?", arrayOf(limit.toString()),
        ).use { c ->
            buildList {
                while (c.moveToNext()) add(jsonOf(
                    "id" to c.getString(0), "title" to c.getString(1).ifBlank { "New chat" },
                    "updated_at" to c.getDouble(2), "model" to c.getString(3),
                    // A plain one-line preview: the list shows it as text, not Markdown.
                    "summary" to (c.getString(4) ?: "").replace(Regex("```[\\s\\S]*?(```|$)"), " ").lineSequence().firstOrNull { it.isNotBlank() }.orEmpty()
                        .replace(Regex("[*_`#>]+"), "").replace(Regex("\\s+"), " ").trim().take(120),
                ))
            }
        }

    fun session(id: String): JsonObject? =
        readableDatabase.rawQuery("SELECT id, title, model, updated FROM sessions WHERE id=?", arrayOf(id)).use { c ->
            if (!c.moveToFirst()) null else jsonOf("session_id" to c.getString(0), "title" to c.getString(1), "model" to c.getString(2),
                "updated_at" to c.getDouble(3))
        }

    fun setTitle(id: String, title: String) {
        writableDatabase.update("sessions", ContentValues().apply { put("title", title.take(120)) }, "id=?", arrayOf(id))
    }

    fun setSessionModel(id: String, model: String) {
        writableDatabase.update("sessions", ContentValues().apply { put("model", model) }, "id=?", arrayOf(id))
    }

    fun touch(id: String) {
        writableDatabase.update("sessions", ContentValues().apply { put("updated", now()) }, "id=?", arrayOf(id))
    }

    fun deleteSession(id: String) {
        writableDatabase.delete("turns", "session_id=?", arrayOf(id))
        writableDatabase.delete("runs", "session_id=?", arrayOf(id))
        writableDatabase.delete("sessions", "id=?", arrayOf(id))
    }

    // ── turns ──────────────────────────────────────────────────────────────

    fun addTurn(sessionId: String, role: String, content: String, meta: JsonObject = JsonObject(emptyMap())): Long {
        val id = writableDatabase.insert("turns", null, ContentValues().apply {
            put("session_id", sessionId); put("role", role); put("content", content); put("meta", meta.toString()); put("created", now())
        })
        touch(sessionId)
        return id
    }

    fun turns(sessionId: String, limit: Int = 500): List<JsonObject> =
        readableDatabase.rawQuery(
            "SELECT id, role, content, meta, created FROM (SELECT * FROM turns WHERE session_id=? ORDER BY id DESC LIMIT ?) ORDER BY id",
            arrayOf(sessionId, limit.toString()),
        ).use { c ->
            buildList {
                while (c.moveToNext()) add(jsonOf(
                    "id" to c.getLong(0), "role" to c.getString(1), "content" to c.getString(2),
                    "meta" to runCatching { JsonCodec.parseToJsonElement(c.getString(3)).obj() }.getOrDefault(JsonObject(emptyMap())),
                    "created_at" to c.getDouble(4),
                ))
            }
        }

    // ── memory ─────────────────────────────────────────────────────────────

    fun addFact(content: String): Long {
        val clean = content.trim().take(1000)
        readableDatabase.rawQuery("SELECT id FROM facts WHERE content=?", arrayOf(clean)).use { if (it.moveToFirst()) return it.getLong(0) }
        return writableDatabase.insert("facts", null, ContentValues().apply { put("content", clean); put("created", now()) })
    }

    fun facts(query: String = "", limit: Int = 200): List<JsonObject> {
        val words = query.lowercase().split(Regex("\\W+")).filter { it.length > 2 }.take(6)
        val sql = if (words.isEmpty()) "SELECT id, content, created FROM facts ORDER BY id DESC LIMIT ?"
        else "SELECT id, content, created FROM facts WHERE " + words.joinToString(" OR ") { "lower(content) LIKE ?" } + " ORDER BY id DESC LIMIT ?"
        val args = words.map { "%$it%" } + limit.toString()
        return readableDatabase.rawQuery(sql, args.toTypedArray()).use { c ->
            buildList { while (c.moveToNext()) add(jsonOf("id" to c.getLong(0), "content" to c.getString(1), "created_at" to c.getDouble(2))) }
        }
    }

    fun deleteFact(id: Long): Boolean = writableDatabase.delete("facts", "id=?", arrayOf(id.toString())) > 0

    // ── sub-agent runs ─────────────────────────────────────────────────────

    fun saveRun(run: JsonObject) {
        writableDatabase.insertWithOnConflict("runs", null, ContentValues().apply {
            put("id", run["id"]?.toString()?.trim('"')); put("session_id", run["session_id"]?.toString()?.trim('"'))
            put("body", run.toString()); put("created", now())
        }, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun runs(sessionId: String, limit: Int = 50): List<JsonObject> =
        readableDatabase.rawQuery("SELECT body FROM runs WHERE session_id=? ORDER BY created DESC LIMIT ?", arrayOf(sessionId, limit.toString())).use { c ->
            buildList { while (c.moveToNext()) runCatching { JsonCodec.parseToJsonElement(c.getString(0)).obj() }.getOrNull()?.let(::add) }
        }

    // ── settings ───────────────────────────────────────────────────────────

    fun get(key: String): String? = readableDatabase.rawQuery("SELECT v FROM kv WHERE k=?", arrayOf(key)).use { if (it.moveToFirst()) it.getString(0) else null }

    fun put(key: String, value: String) {
        writableDatabase.insertWithOnConflict("kv", null, ContentValues().apply { put("k", key); put("v", value) }, SQLiteDatabase.CONFLICT_REPLACE)
    }
}
