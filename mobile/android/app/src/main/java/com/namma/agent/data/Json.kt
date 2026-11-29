package com.namma.agent.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.longOrNull

/**
 * The server's API is wide and evolves quickly, so the app reads it as plain
 * JSON trees with forgiving accessors instead of rigid DTOs: a renamed or new
 * field never crashes the app, it just reads as empty.
 */
val JsonCodec = Json {
    ignoreUnknownKeys = true
    isLenient = true
    explicitNulls = false
    encodeDefaults = true
}

fun JsonElement?.obj(): JsonObject = this as? JsonObject ?: JsonObject(emptyMap())
fun JsonElement?.arr(): JsonArray = this as? JsonArray ?: JsonArray(emptyList())

fun JsonObject.o(key: String): JsonObject = this[key].obj()
fun JsonObject.a(key: String): JsonArray = this[key].arr()
fun JsonObject.objs(key: String): List<JsonObject> = a(key).mapNotNull { it as? JsonObject }

fun JsonObject.s(key: String, default: String = ""): String {
    val v = this[key]
    return when {
        v == null || v is JsonNull -> default
        v is JsonPrimitive -> v.content
        else -> v.toString()
    }
}

fun JsonObject.sOrNull(key: String): String? {
    val v = this[key]
    return if (v == null || v is JsonNull) null else (v as? JsonPrimitive)?.content ?: v.toString()
}

fun JsonObject.i(key: String, default: Int = 0): Int =
    (this[key] as? JsonPrimitive)?.let { it.longOrNull?.toInt() ?: it.doubleOrNull?.toInt() } ?: default

fun JsonObject.l(key: String, default: Long = 0): Long =
    (this[key] as? JsonPrimitive)?.let { it.longOrNull ?: it.doubleOrNull?.toLong() } ?: default

fun JsonObject.d(key: String): Double? = (this[key] as? JsonPrimitive)?.doubleOrNull

fun JsonObject.b(key: String, default: Boolean = false): Boolean {
    val p = this[key] as? JsonPrimitive ?: return default
    return p.booleanOrNull ?: p.longOrNull?.let { it != 0L } ?: default
}

fun JsonArray.strings(): List<String> = mapNotNull { (it as? JsonPrimitive)?.content }

fun jsonOf(vararg pairs: Pair<String, Any?>): JsonObject = JsonObject(pairs.associate { (k, v) -> k to toJson(v) })

fun toJson(v: Any?): JsonElement = when (v) {
    null -> JsonNull
    is JsonElement -> v
    is String -> JsonPrimitive(v)
    is Number -> JsonPrimitive(v)
    is Boolean -> JsonPrimitive(v)
    is Map<*, *> -> JsonObject(v.entries.associate { (k, value) -> k.toString() to toJson(value) })
    is Iterable<*> -> JsonArray(v.map { toJson(it) })
    is Array<*> -> JsonArray(v.map { toJson(it) })
    else -> JsonPrimitive(v.toString())
}

/** ISO-8601 (server) or epoch seconds → epoch millis, best effort. */
fun parseTime(raw: String?): Long {
    if (raw.isNullOrBlank()) return 0
    raw.toDoubleOrNull()?.let { return (it * 1000).toLong() }
    return try {
        java.time.OffsetDateTime.parse(raw).toInstant().toEpochMilli()
    } catch (_: Exception) {
        try {
            java.time.LocalDateTime.parse(raw.take(19)).atZone(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli()
        } catch (_: Exception) {
            0
        }
    }
}

/** "just now", "5m", "3h", "Tue", "12 Mar" — short relative stamps for lists. */
fun relativeTime(millis: Long, now: Long = System.currentTimeMillis()): String {
    if (millis <= 0) return ""
    val diff = (now - millis) / 1000
    return when {
        diff < 60 -> "now"
        diff < 3600 -> "${diff / 60}m"
        diff < 86400 -> "${diff / 3600}h"
        diff < 6 * 86400 -> java.time.Instant.ofEpochMilli(millis).atZone(java.time.ZoneId.systemDefault())
            .dayOfWeek.getDisplayName(java.time.format.TextStyle.SHORT, java.util.Locale.getDefault())
        else -> java.time.format.DateTimeFormatter.ofPattern("d MMM")
            .format(java.time.Instant.ofEpochMilli(millis).atZone(java.time.ZoneId.systemDefault()))
    }
}
