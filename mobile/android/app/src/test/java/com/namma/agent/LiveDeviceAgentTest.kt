package com.namma.agent

import androidx.test.core.app.ApplicationProvider
import com.namma.agent.data.o
import com.namma.agent.data.s
import com.namma.agent.device.DeviceAgent
import com.namma.agent.device.Sealer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import org.junit.After
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.util.Collections

/**
 * Real turns on a real model (opt-in): set NAMMA_LIVE_BASE to an OpenAI-compatible
 * base URL (a local key-adding proxy, so no key is needed here) and
 * NAMMA_LIVE_MODEL. Prints every event so the behaviour can be read.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = android.app.Application::class)
class LiveDeviceAgentTest {
    private val base = System.getenv("NAMMA_LIVE_BASE").orEmpty()
    private val model = System.getenv("NAMMA_LIVE_MODEL").orEmpty()
    private val events = Collections.synchronizedList(mutableListOf<JsonObject>())
    private val scope = CoroutineScope(Dispatchers.Default)
    private val out = File("build/live").apply { mkdirs() }

    @After fun tearDown() { scope.cancel() }

    private fun agent(): DeviceAgent {
        assumeTrue("set NAMMA_LIVE_BASE / NAMMA_LIVE_MODEL", base.isNotBlank() && model.isNotBlank())
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        File(ctx.filesDir, "workspace").deleteRecursively()
        val a = DeviceAgent(ctx, dbName = null, sealer = object : Sealer {
            override fun seal(plain: String) = plain
            override fun open(sealed: String) = sealed
        })
        a.addModel("live", "openai_compat", base, model, "Live", "")
        scope.launch { a.events.collect { events += it } }
        Thread.sleep(200)
        return a
    }

    private fun turn(a: DeviceAgent, text: String, name: String, sid: String? = null, approve: Boolean = true): String {
        val start = events.size
        a.startTurn(text, sid, "agent", name, name, null)
        val until = System.currentTimeMillis() + 240_000
        val log = StringBuilder("## $text\n")
        var done: JsonObject? = null
        while (System.currentTimeMillis() < until && done == null) {
            Thread.sleep(100)
            val now = synchronized(events) { events.drop(start).toList() }
            now.filter { it.s("type") == "approval_request" }.forEach { ask ->
                a.answerApproval(ask.s("id"), approve, "once")
            }
            done = now.firstOrNull { it.s("type") in setOf("turn_result", "error") && it.s("turn_ref") == name }
        }
        val seen = synchronized(events) { events.drop(start).toList() }
        for (e in seen) when (e.s("type")) {
            "token" -> Unit
            "tool_started" -> log.append("→ ${e.s("tool")} ${e["args"]}\n")
            "tool_finished" -> log.append("← ${e.s("tool")} ok=${e.s("ok")} ${e.s("summary").take(160).replace('\n', ' ')}\n")
            "subagent" -> e.o("run").let { r -> log.append("  [sub ${r.s("name")}] ${r.s("status")} ${r.s("current_tool")}\n") }
            "approval_request" -> log.append("? approve ${e.s("tool")} → $approve\n")
            "preamble" -> log.append("… ${e.s("text").take(200)}\n")
            "turn_result" -> log.append("= ${e.s("content")}\n  tokens=${e.s("tokens")} ttft=${e.s("ttft")}\n")
            "error" -> log.append("! ${e.s("message")}\n")
            else -> log.append("  (${e.s("type")})\n")
        }
        File(out, "$name.md").writeText(log.toString())
        println(log)
        return done?.s("session_id").orEmpty()
    }

    @Test fun liveTurns() {
        val a = agent()
        val sid = turn(a, "Remember that I like filter coffee and live in Bengaluru. Then tell me what time it is here.", "t1_memory_time")
        turn(a, "Search the web for two well-known filter coffee places in Bengaluru and give me a short list with one line each.", "t2_web", sid)
        turn(a, "Use two sub-agents in parallel: one finds the population of Mysuru, the other finds the population of Mangaluru. Then compare them in one sentence.", "t3_subagents", sid)
        turn(a, "Write a file called shopping.md with milk, coffee powder and bananas as a checklist, then show me what's in my workspace.", "t4_files", sid)
        turn(a, "Delete shopping.md.", "t5_delete_declined", sid, approve = false)
        turn(a, "Draft an email to friend@example.com inviting them for coffee on Saturday.", "t6_email_intent", sid)
        turn(a, "What can't you do on this phone compared to the desktop agent? Two sentences.", "t7_limits", sid)
    }
}
