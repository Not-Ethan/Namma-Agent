package com.namma.agent

import androidx.test.core.app.ApplicationProvider
import com.namma.agent.data.JsonCodec
import com.namma.agent.data.ServerProfile
import com.namma.agent.data.altUrlsFrom
import com.namma.agent.data.b
import com.namma.agent.data.i
import com.namma.agent.data.jsonOf
import com.namma.agent.data.o
import com.namma.agent.data.obj
import com.namma.agent.data.objs
import com.namma.agent.data.orderRuns
import com.namma.agent.data.parseRun
import com.namma.agent.data.s
import com.namma.agent.device.DeviceAgent
import com.namma.agent.device.DeviceApi
import com.namma.agent.device.PhoneTools
import com.namma.agent.device.Sealer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.util.Collections

/** Keys stay readable in tests (Robolectric has no Android Keystore). */
private object PlainSealer : Sealer {
    override fun seal(plain: String) = "sealed:$plain"
    override fun open(sealed: String) = sealed.removePrefix("sealed:")
}

/**
 * The agent that runs on the phone itself, against a fake model provider:
 * the tool loop, the server-shaped event stream, approvals, parallel
 * sub-agents, and the REST answers the screens rely on.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = android.app.Application::class)
class DeviceAgentTest {
    private val server = MockWebServer()
    private val bodies = Collections.synchronizedList(mutableListOf<String>())
    private val events = Collections.synchronizedList(mutableListOf<JsonObject>())
    private val scope = CoroutineScope(Dispatchers.Default)

    @After fun tearDown() { scope.cancel(); runCatching { server.shutdown() } }

    private fun sse(vararg chunks: String) = MockResponse().setHeader("Content-Type", "text/event-stream")
        .setBody(chunks.joinToString("") { "data: $it\n\n" })

    private fun openAiText(text: String) = sse("""{"choices":[{"delta":{"content":${JsonCodec.encodeToString(kotlinx.serialization.json.JsonPrimitive.serializer(), kotlinx.serialization.json.JsonPrimitive(text))}}}]}""", "[DONE]")

    private fun openAiCalls(vararg calls: Pair<String, String>) = sse(
        """{"choices":[{"delta":{"tool_calls":[${calls.mapIndexed { i, (name, args) ->
            """{"index":$i,"id":"call$i","function":{"name":"$name","arguments":${JsonCodec.encodeToString(kotlinx.serialization.json.JsonPrimitive.serializer(), kotlinx.serialization.json.JsonPrimitive(args))}}}"""
        }.joinToString(",")}]}}]}""", "[DONE]")

    private fun agent(type: String = "openai_compat", route: (String) -> MockResponse): DeviceAgent {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val body = request.body.readUtf8()
                bodies += body
                return route(body)
            }
        }
        server.start()
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        File(ctx.filesDir, "workspace").deleteRecursively()
        val a = DeviceAgent(ctx, dbName = null, sealer = PlainSealer)
        val base = server.url("/").toString().trimEnd('/') + if (type == "openai_compat") "/v1" else ""
        a.addModel("test", type, base, "test-model", "Test model", "sk-test")
        scope.launch { a.events.collect { events += it } }
        Thread.sleep(150)
        return a
    }

    private fun waitFor(type: String, timeoutMs: Long = 15_000): JsonObject {
        val until = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < until) {
            synchronized(events) { events.firstOrNull { it.s("type") == type } }?.let { return it }
            Thread.sleep(25)
        }
        throw AssertionError("no $type event; saw ${synchronized(events) { events.map { it.s("type") } }}")
    }

    private fun types() = synchronized(events) { events.map { it.s("type") } }

    @Test fun toolLoopRemembersAndAnswers() {
        val a = agent { body -> if (body.contains("\"role\":\"tool\"")) openAiText("Noted — filter coffee it is.") else openAiCalls("remember" to """{"fact":"Likes filter coffee"}""") }
        a.startTurn("Remember that I like filter coffee", null, "agent", "ref1", "ref1", null)
        val result = waitFor("turn_result")
        assertEquals("Noted — filter coffee it is.", result.s("content"))
        assertEquals(listOf("session_started", "prompt_saved", "session_titled"), types().take(3))
        assertTrue(types().containsAll(listOf("tool_started", "tool_finished", "token", "turn_result")))
        val finished = waitFor("tool_finished")
        assertEquals("remember", finished.s("tool")); assertTrue(finished.b("ok"))
        assertEquals("ref1", result.s("client_ref"))
        // The fact landed in the phone's memory, and both turns in the chat.
        assertEquals(listOf("Likes filter coffee"), a.db.facts().map { it.s("content") })
        val sid = result.s("session_id")
        assertEquals(listOf("user", "assistant"), a.db.turns(sid).map { it.s("role") })
        // The provider got the tool result back on the call's id, with the key as a bearer token.
        val second = JsonCodec.parseToJsonElement(bodies[1]).obj()
        val toolMsg = second["messages"]!!.let { it as kotlinx.serialization.json.JsonArray }.map { it.obj() }.first { it.s("role") == "tool" }
        assertEquals("call0", toolMsg.s("tool_call_id"))
        assertTrue(second["tools"].toString().contains("\"name\":\"web_search\""))
        // Phone tools, not the desktop's shell.
        assertFalse(second["tools"].toString().contains("run_command"))
        assertTrue(JsonCodec.parseToJsonElement(bodies[0]).obj().s("model") == "test-model")
    }

    @Test fun aChatOpenedMidTurnShowsItsProgress() {
        val a = agent { body ->
            if (body.contains("\"role\":\"tool\"")) openAiText("All saved.").setBodyDelay(2500, java.util.concurrent.TimeUnit.MILLISECONDS)
            else sse("""{"choices":[{"delta":{"reasoning":"Save the fact first."}}]}""",
                """{"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"remember","arguments":"{\"fact\":\"Plays BGMI\"}"}}]}}]}""", "[DONE]")
        }
        a.startTurn("Remember I play BGMI", null, "agent", "r", "r", null)
        waitFor("tool_finished")
        val sid = waitFor("session_started").s("session_id")
        val live = runBlocking { DeviceApi(a).get("/api/sessions/$sid") }.o("live")
        assertTrue(live.b("running"))
        val steps = live["steps"] as kotlinx.serialization.json.JsonArray
        assertEquals("Save the fact first.", steps[0].obj().s("text"))
        assertEquals("ok", steps.map { it.obj() }.first { it.s("kind") == "tool" }.s("state"))
        waitFor("turn_result")
        assertTrue(runBlocking { DeviceApi(a).get("/api/sessions/$sid") }["live"] is kotlinx.serialization.json.JsonNull)
    }

    @Test fun chatModeSendsNoTools() {
        val a = agent { openAiText("Just talking.") }
        a.startTurn("hi", null, "chat", "r", "r", null)
        assertEquals("Just talking.", waitFor("turn_result").s("content"))
        assertFalse(JsonCodec.parseToJsonElement(bodies[0]).obj().containsKey("tools"))
    }

    @Test fun destructiveToolsWaitForApproval() {
        val a = agent { body ->
            if (body.contains("\"role\":\"tool\"")) openAiText("Okay, I left it alone.") else openAiCalls("delete_file" to """{"path":"notes.txt"}""")
        }
        val f = File(a.tools.workspace, "notes.txt").apply { writeText("keep me") }
        a.startTurn("delete my notes", null, "agent", "r", "r", null)
        val ask = waitFor("approval_request")
        assertEquals("delete_file", ask.s("tool"))
        a.answerApproval(ask.s("id"), approved = false, scope = "once")
        waitFor("turn_result")
        assertTrue("declined: the file stays", f.exists())
        assertFalse(waitFor("tool_finished").b("ok", true))
    }

    @Test fun subAgentsRunInParallelAndShowAsRuns() {
        val a = agent { body ->
            when {
                body.contains("You are a focused sub-agent") && body.contains("Prices") -> openAiText("Prices: ₹4,200 return.")
                body.contains("You are a focused sub-agent") -> openAiText("Weather: sunny, 24°C.")
                body.contains("\"role\":\"tool\"") -> openAiText("Go — it's cheap and sunny.")
                else -> openAiCalls("delegate_task" to """{"name":"Prices","goal":"Prices to Coorg"}""",
                    "delegate_task" to """{"name":"Weather","goal":"Weather in Coorg"}""")
            }
        }
        a.startTurn("Should I go to Coorg this weekend?", null, "agent", "r", "r", null)
        val result = waitFor("turn_result")
        assertEquals("Go — it's cheap and sunny.", result.s("content"))
        val runs = synchronized(events) { events.filter { it.s("type") == "subagent" }.mapNotNull { parseRun(it.o("run")) } }
        val final = runs.groupBy { it.id }.mapValues { it.value.last() }
        assertEquals(2, final.size)
        assertTrue(final.values.all { it.status == "completed" })
        assertEquals(setOf("Prices", "Weather"), final.values.map { it.name }.toSet())
        assertTrue(final.values.any { it.summary.contains("₹4,200") })
        // ...and the chat's run list survives a reload (GET /api/runs).
        val listed = runBlocking { DeviceApi(a).get("/api/runs?session_id=${result.s("session_id")}") }.objs("runs")
        assertEquals(2, listed.size)
    }

    @Test fun anthropicStreamingWithToolUse() {
        val a = agent("anthropic") { body ->
            if (body.contains("tool_result")) sse(
                """{"type":"message_start","message":{"usage":{"input_tokens":12}}}""",
                """{"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"It's "}}""",
                """{"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"done."}}""",
                """{"type":"message_delta","usage":{"output_tokens":3}}""")
            else sse(
                """{"type":"message_start","message":{"usage":{"input_tokens":10}}}""",
                """{"type":"content_block_start","index":0,"content_block":{"type":"tool_use","id":"tu1","name":"write_file"}}""",
                """{"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"{\"path\":\"list.md\","}}""",
                """{"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"\"content\":\"- milk\"}"}}""")
        }
        a.startTurn("make a shopping list", null, "agent", "r", "r", null)
        assertEquals("It's done.", waitFor("turn_result").s("content"))
        assertEquals("- milk", File(a.tools.workspace, "list.md").readText())
        val second = JsonCodec.parseToJsonElement(bodies[1]).obj()
        assertTrue(second.toString().contains("\"tool_use_id\":\"tu1\""))
        assertTrue(server.takeRequest().getHeader("x-api-key") == "sk-test")
    }

    // Found on live runs against a free-tier provider (2026-11-29):

    @Test fun rateLimitsAreWaitedOutNotFatal() {
        var calls = 0
        val a = agent {
            if (++calls == 1) MockResponse().setResponseCode(429)
                .setBody("""{"error":{"message":"Rate limit reached on tokens per minute. Please try again in 0.2s."}}""")
            else openAiText("Back in business.")
        }
        a.startTurn("hi", null, "agent", "r", "r", null)
        assertEquals("Back in business.", waitFor("turn_result").s("content"))
        assertTrue(waitFor("preamble").s("text").contains("slow down"))
    }

    @Test fun anInventedToolIsRetriedWithTheRealNames() {
        var calls = 0
        val a = agent { body ->
            if (++calls == 1) MockResponse().setResponseCode(400)
                .setBody("""{"error":{"message":"tool call validation failed: attempted to call tool 'web_find' which was not in request.tools","code":"tool_use_failed"}}""")
            else if (body.contains("Only these tools exist")) openAiText("Fixed.") else openAiText("no nudge")
        }
        a.startTurn("search something", null, "agent", "r", "r", null)
        assertEquals("Fixed.", waitFor("turn_result").s("content"))
    }

    @Test fun tooLargeRequestsAreRetriedWithOldToolResultsTrimmed() {
        val a = agent { body ->
            when {
                body.contains("\"role\":\"tool\"") && body.contains("x".repeat(2000)) -> MockResponse().setResponseCode(413)
                    .setBody("""{"error":{"message":"Request too large for model"}}""")
                body.contains("\"role\":\"tool\"") -> openAiText("Summarised.")
                else -> openAiCalls("read_file" to """{"path":"big.txt"}""")
            }
        }
        File(a.tools.workspace, "big.txt").writeText("x".repeat(5000))
        a.startTurn("summarise big.txt", null, "agent", "r", "r", null)
        assertEquals("Summarised.", waitFor("turn_result").s("content"))
    }

    @Test fun aSubAgentOutOfStepsStillReports() {
        val a = agent { body ->
            when {
                // Like Groq: a call with no tools whose history still has tool messages is refused.
                body.contains("You are a focused sub-agent") && body.contains("out of steps") && !body.contains("\"tools\"") ->
                    MockResponse().setResponseCode(400).setBody("""{"error":{"message":"Tool choice is none, but model called a tool"}}""")
                body.contains("You are a focused sub-agent") && body.contains("out of steps") -> openAiText("Partial: Mysuru ~1.2M (2011 census).")
                body.contains("You are a focused sub-agent") -> openAiCalls("web_search" to """{"query":"Mysuru population"}""")   // never stops searching
                body.contains("\"role\":\"tool\"") -> openAiText("Mysuru has about 1.2 million people.")
                else -> openAiCalls("delegate_task" to """{"name":"Mysuru","goal":"Population of Mysuru"}""")
            }
        }
        a.startTurn("How many people live in Mysuru?", null, "agent", "r", "r", null)
        waitFor("turn_result", 60_000)
        val done = synchronized(events) { events.filter { it.s("type") == "subagent" }.mapNotNull { parseRun(it.o("run")) } }.last()
        assertEquals("completed", done.status)
        assertTrue(done.summary, done.summary.startsWith("Partial: Mysuru"))
    }

    @Test fun stepLimitsComeFromSettings() = runBlocking {
        val searches = java.util.concurrent.atomic.AtomicInteger()
        val a = agent { body ->
            when {
                body.contains("You are a focused sub-agent") && body.contains("out of steps") -> openAiText("Partial report.")
                body.contains("You are a focused sub-agent") -> { searches.incrementAndGet(); openAiCalls("web_search" to """{"query":"q"}""") }
                body.contains("\"role\":\"tool\"") -> openAiText("Done.")
                else -> openAiCalls("delegate_task" to """{"name":"Look","goal":"Look something up"}""")
            }
        }
        val api = DeviceApi(a)
        // Defaults, then Settings → Behavior edits (0 = default, capped at 100).
        assertEquals(DeviceAgent.MAX_STEPS, api.get("/api/device/settings").i("step_limit"))
        assertEquals(DeviceAgent.SUB_MAX_STEPS, api.get("/api/device/settings").i("sub_step_limit"))
        api.post("/api/device/settings", jsonOf("sub_step_limit" to 3, "step_limit" to 500))
        assertEquals(3, a.subStepLimit())
        assertEquals(100, a.stepLimit())
        a.startTurn("Look it up", null, "agent", "r", "r", null)
        waitFor("turn_result", 60_000)
        val done = synchronized(events) { events.filter { it.s("type") == "subagent" }.mapNotNull { parseRun(it.o("run")) } }.last()
        assertEquals(3, done.stepLimit)
        assertEquals(3, searches.get())                       // three tool rounds, then the write-up
        assertTrue(done.summary.startsWith("Partial report"))
        api.post("/api/device/settings", jsonOf("sub_step_limit" to 0))
        assertEquals(DeviceAgent.SUB_MAX_STEPS, a.subStepLimit())
    }

    @Test fun noModelSaysWhereToAddOne() {
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        val a = DeviceAgent(ctx, dbName = null, sealer = PlainSealer)
        scope.launch { a.events.collect { events += it } }
        Thread.sleep(150)
        a.startTurn("hello", null, "agent", "r", "r", null)
        assertTrue(waitFor("error").s("message").contains("Settings → Model"))
    }

    @Test fun deviceApiAnswersTheScreensAndRefusesServerFeatures() = runBlocking {
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        val a = DeviceAgent(ctx, dbName = null, sealer = PlainSealer)
        val api = DeviceApi(a)
        val cfg = api.get("/api/config")
        assertEquals("device", cfg.s("runs_on"))
        assertEquals("", cfg.s("model"))                         // nothing configured → no phantom default
        a.addModel("anthropic", "anthropic", "https://api.anthropic.com", "claude-sonnet-5-5", "Sonnet", "sk-ant-x")
        assertEquals("Sonnet", api.get("/api/config").s("model"))
        assertEquals(1, api.get("/api/configured_models").objs("models").size)
        assertFalse(api.get("/api/configured_models").toString().contains("sk-ant-x"))   // keys never leave the store
        api.post("/api/memory/facts", jsonOf("content" to "Lives in Mysuru"))
        assertEquals("Lives in Mysuru", api.get("/api/memory/facts?q=mysuru").objs("facts").single().s("content"))
        val up = api.upload("/api/upload", "../../evil.txt", "text/plain", "hi".toByteArray())
        assertTrue(up.s("path").startsWith("uploads/"))
        assertFalse(up.s("path").contains(".."))
        val err = runCatching { api.get("/api/projects") }.exceptionOrNull()
        assertTrue(err?.message.orEmpty().contains("desktop/server feature"))
    }

    @Test fun workspacePathsCannotEscape() {
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        val tools = PhoneTools(ctx, com.namma.agent.device.DeviceDb(ctx, null))
        assertTrue(runCatching { tools.resolve("../../databases/x.db") }.isFailure)
        assertTrue(tools.resolve("notes/a.txt").path.startsWith(tools.workspace.canonicalPath))
    }

    @Test fun webHelpers() {
        val html = """<html><head><title>x</title><script>var a=1</script></head><body><h1>Hello &amp; welcome</h1><p>Line two</p></body></html>"""
        assertEquals("Hello & welcome\nLine two", PhoneTools.htmlToText(html))
        // A news page: the story, not the menu (seen live on a real site).
        val news = "<html><body><nav>HOME WORLD CRICKET FOOD</nav><header>Site</header><article><h1>Best filter coffee</h1><p>" +
            "Brahmin's Coffee Bar is a Basavanagudi institution. ".repeat(12) + "</p></article><footer>© 2026</footer></body></html>"
        val text = PhoneTools.htmlToText(news)
        assertTrue(text.startsWith("Best filter coffee")); assertFalse(text.contains("CRICKET")); assertFalse(text.contains("©"))
        val ddg = """<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpage&amp;rut=1">Example <b>Page</b></a>
            <a class="result__snippet" href="x">A <b>great</b> page.</a>"""
        assertEquals(listOf(Triple("Example Page", "https://example.com/page", "A great page.")), PhoneTools.parseDuckDuckGo(ddg))
        assertTrue(PhoneTools.isPrivate(java.net.InetAddress.getByName("192.168.1.5")))
        assertTrue(PhoneTools.isPrivate(java.net.InetAddress.getByName("127.0.0.1")))
        assertFalse(PhoneTools.isPrivate(java.net.InetAddress.getByName("93.184.216.34")))
    }
}

/** Sub-agent runs and routes, parsed the way the server sends them. */
class RoutesAndRunsTest {
    @Test fun runsParseAndNestUnderTheirParent() {
        val raw = JsonCodec.parseToJsonElement("""[
            {"id":"c1","parent_id":"p1","name":"Child","status":"running","current_tool":"web_fetch","created_at":"2","meta":{"trail":[{"tool":"web_fetch","args":"x","status":"running"}]}},
            {"id":"p1","parent_id":null,"name":"Parent","status":"completed","created_at":"1","summary":"done","meta":{"persona":{"name":"Seneca"},"stats":{"tokens":120,"seconds":3.5}}},
            {"id":"o1","parent_id":"gone","name":"Orphan","status":"failed","created_at":"3","error":"boom"}]""")
        val runs = (raw as kotlinx.serialization.json.JsonArray).mapNotNull { parseRun(it.obj()) }
        assertEquals(listOf("p1", "c1", "o1"), orderRuns(runs).map { it.id })
        val parent = runs.first { it.id == "p1" }
        assertEquals("Seneca", parent.persona); assertEquals(120, parent.tokens); assertFalse(parent.active)
        assertTrue(runs.first { it.id == "c1" }.active)
        assertEquals("web_fetch", runs.first { it.id == "c1" }.trail.single().tool)
        assertEquals(null, parseRun(jsonOf("name" to "no id")))
    }

    @Test fun otherAddressesOfTheSameAgent() {
        val urls = jsonOf("public" to "https://agent.example.com/", "lan" to listOf("http://192.168.1.20:8765", "http://127.0.0.1:8000"))
        assertEquals(listOf("https://agent.example.com", "http://192.168.1.20:8765"), altUrlsFrom(urls))
        assertEquals(listOf("https://agent.example.com"), altUrlsFrom(urls, except = "http://192.168.1.20:8765"))
        val p = ServerProfile(id = "x", url = "http://192.168.1.20:8765", altUrls = listOf("https://agent.example.com", "http://192.168.1.20:8765"))
        assertEquals(listOf("http://192.168.1.20:8765", "https://agent.example.com"), p.routes)
        val device = ServerProfile(id = "device", url = ServerProfile.DEVICE_URL, kind = ServerProfile.KIND_DEVICE)
        assertTrue(device.isDevice); assertEquals(emptyList<String>(), device.routes); assertEquals("This phone", device.displayName)
    }
}
