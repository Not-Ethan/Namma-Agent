package com.namma.agent.device

import com.namma.agent.data.b
import com.namma.agent.data.jsonOf
import com.namma.agent.data.s
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import java.util.concurrent.ConcurrentHashMap

/**
 * The on-device agent's twin of server/live_turns.py: what each running turn has
 * shown so far (streamed text, thinking, notes, tool steps, pending approvals),
 * so the chat can be left and reopened mid-turn without losing it. Steps use the
 * server's shape (agent.py _record_step), so the chat reads both the same way.
 */
class DeviceLive {
    private class Turn(val turnRef: String) {
        val text = StringBuilder()
        val steps = mutableListOf<MutableMap<String, Any?>>()
        val approvals = mutableListOf<JsonObject>()
    }

    private val turns = ConcurrentHashMap<String, Turn>()

    @Synchronized
    fun feed(e: JsonObject) {
        val type = e.s("type")
        if (type == "approval_resolved") { turns.values.forEach { t -> t.approvals.removeAll { it.s("id") == e.s("id") } }; return }
        val sid = e.s("session_id").ifBlank { return }
        if (type == "session_started") { turns[sid] = Turn(e.s("turn_ref")); return }
        val t = turns[sid] ?: return
        when (type) {
            "turn_result", "error" -> turns.remove(sid)
            "stopped" -> if (!e.b("running")) turns.remove(sid)
            "token" -> t.text.append(e.s("text"))
            "thinking" -> {
                val last = t.steps.lastOrNull()
                if (last != null && last["kind"] == "thinking") last["text"] = (last["text"] as String) + e.s("text")
                else t.steps += mutableMapOf("kind" to "thinking", "text" to e.s("text"))
            }
            "preamble" -> {
                (e["visible"] as? kotlinx.serialization.json.JsonPrimitive)?.takeIf { it.isString }?.let { t.text.setLength(0); t.text.append(it.content) }
                t.steps += mutableMapOf("kind" to "preamble", "text" to e.s("text"))
            }
            "tool_started" -> t.steps += mutableMapOf("kind" to "tool", "tool" to e.s("tool"), "args" to e["args"], "state" to "running", "call_id" to e.s("call_id"))
            "tool_finished" -> t.steps.firstOrNull { it["kind"] == "tool" && it["state"] == "running" && (it["call_id"] == e.s("call_id") || it["tool"] == e.s("tool")) }
                ?.let { it["state"] = if (e.b("ok", true)) "ok" else "fail"; it["summary"] = e.s("summary") }
            "todo_updated" -> {
                t.steps.removeAll { it["kind"] == "plan" }
                t.steps += mutableMapOf("kind" to "plan", "plan" to e["todos"])
            }
            "approval_request" -> t.approvals += jsonOf("id" to e.s("id"), "tool" to e.s("tool"), "args" to e["args"])
        }
    }

    /** `live` for GET /api/sessions/{id}, or null when nothing is running. */
    @Synchronized
    fun get(sessionId: String): JsonObject? {
        val t = turns[sessionId] ?: return null
        return jsonOf(
            "running" to true, "turn_ref" to t.turnRef.ifBlank { null }, "text" to t.text.toString(),
            "steps" to t.steps.map { step -> JsonObject(step.mapValues { (_, v) -> com.namma.agent.data.toJson(v as Any?) as JsonElement }) },
            "approvals" to t.approvals.toList(),
        )
    }
}
