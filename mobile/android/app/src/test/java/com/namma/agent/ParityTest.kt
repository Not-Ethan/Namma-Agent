package com.namma.agent

import androidx.test.core.app.ApplicationProvider
import com.namma.agent.data.JsonCodec
import com.namma.agent.data.SubRun
import com.namma.agent.data.obj
import com.namma.agent.data.runBudgetLine
import com.namma.agent.data.s
import com.namma.agent.device.DeviceAgent
import com.namma.agent.device.DevicePersona
import com.namma.agent.device.LlmClient
import com.namma.agent.device.ModelProfile
import com.namma.agent.device.Sealer
import com.namma.agent.device.ThinkSplitter
import com.namma.agent.device.ToolSpec
import com.namma.agent.data.jsonOf
import com.namma.agent.ui.chat.Msg
import com.namma.agent.ui.chat.turnStats
import com.namma.agent.ui.components.MdBlock
import com.namma.agent.ui.components.parseMarkdown
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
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

/**
 * The agent on the phone behaves like the desktop one (owner report 2026-11-29,
 * with a screenshot: gpt-5.6-terra refused tools on the phone, worked on the desktop).
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = android.app.Application::class)
class ParityTest {
    private val server = MockWebServer()
    private val bodies = Collections.synchronizedList(mutableListOf<String>())
    private val events = Collections.synchronizedList(mutableListOf<JsonObject>())
    private val scope = CoroutineScope(Dispatchers.Default)
    private val tool = ToolSpec("web_search", "Search", jsonOf("type" to "object", "properties" to jsonOf()))

    @After fun tearDown() { scope.cancel(); runCatching { server.shutdown() } }

    private fun profile(model: String, base: String = "https://api.openai.com/v1") =
        ModelProfile("m", "", "openai", "openai_compat", base, model, "")

    @Test fun gpt56RequestsFollowTheDesktopRules() {
        val b = LlmClient.openAiBody(profile("gpt-5.6-terra"), emptyList(), listOf(tool))
        assertEquals("none", (b["reasoning_effort"] as JsonPrimitive).content)
        assertFalse("gpt-5.6 rejects a custom temperature", "temperature" in b)
        assertTrue("max_completion_tokens" in b && "max_tokens" !in b)
        // A Groq model: the classic parameters, the desktop's temperature and cap.
        val g = LlmClient.openAiBody(profile("llama-3.3-70b-versatile", "https://api.groq.com/openai/v1"), emptyList(), listOf(tool))
        assertEquals("0.3", (g["temperature"] as JsonPrimitive).content)
        assertEquals("8192", (g["max_tokens"] as JsonPrimitive).content)
        assertFalse("reasoning_effort" in g)
        // No tools → no reasoning_effort, even for gpt-5.6.
        assertFalse("reasoning_effort" in LlmClient.openAiBody(profile("gpt-5.6-terra"), emptyList(), emptyList()))
    }

    @Test fun theErrorFromTheScreenshotIsRepaired() {
        val b = LlmClient.openAiBody(profile("gpt-7-nova"), emptyList(), listOf(tool))
        val err = "Function tools with reasoning_effort are not supported for gpt-7-nova in /v1/chat/completions. " +
            "To use function tools, use /v1/responses or set reasoning_effort to 'none'."
        assertTrue(LlmClient.repairParams(b, err.lowercase()))
        assertEquals("none", (b["reasoning_effort"] as JsonPrimitive).content)
        assertFalse("nothing left to change", LlmClient.repairParams(b, err.lowercase()))
        val t = LlmClient.openAiBody(profile("llama-x", "https://x.example/v1"), emptyList(), emptyList())
        assertTrue(LlmClient.repairParams(t, "unsupported value: 'temperature' does not support 0.3 with this model."))
        assertFalse("temperature" in t)
        assertTrue(LlmClient.repairParams(t, "unsupported parameter: 'max_tokens' is not supported with this model. use 'max_completion_tokens' instead."))
        assertTrue("max_completion_tokens" in t)
    }

    @Test fun aTurnRecoversFromTheReasoningEffortError() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val body = request.body.readUtf8()
                bodies += body
                return if (!body.contains("\"reasoning_effort\":\"none\"")) MockResponse().setResponseCode(400).setBody(
                    """{"error":{"message":"Function tools with reasoning_effort are not supported for gpt-7-nova in /v1/chat/completions. To use function tools, use /v1/responses or set reasoning_effort to 'none'."}}""")
                else MockResponse().setHeader("Content-Type", "text/event-stream").setBody(
                    "data: {\"choices\":[{\"delta\":{\"reasoning\":\"The user wants news.\"}}]}\n\n" +
                        "data: {\"choices\":[{\"delta\":{\"content\":\"<think>quietly</think>Here's the latest.\"}}]}\n\ndata: [DONE]\n\n")
            }
        }
        server.start()
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        val a = DeviceAgent(ctx, dbName = null, sealer = object : Sealer {
            override fun seal(plain: String) = plain
            override fun open(sealed: String) = sealed
        })
        a.addModel("openai", "openai_compat", server.url("/v1").toString().trimEnd('/'), "gpt-7-nova", "", "sk")
        scope.launch { a.events.collect { events += it } }
        Thread.sleep(150)
        a.startTurn("What's happening in BGMI eSports?", null, "agent", "r", "r", null)
        val until = System.currentTimeMillis() + 15_000
        while (System.currentTimeMillis() < until && synchronized(events) { events.none { it.s("type") in setOf("turn_result", "error") } }) Thread.sleep(25)
        val result = synchronized(events) { events.first { it.s("type") in setOf("turn_result", "error") } }
        assertEquals("turn_result", result.s("type"))
        assertEquals("Here's the latest.", result.s("content"))        // no <think> text in the answer
        val thinking = synchronized(events) { events.filter { it.s("type") == "thinking" }.joinToString { it.s("text") } }
        assertTrue(thinking, thinking.contains("The user wants news.") && thinking.contains("quietly"))
        assertEquals(2, bodies.size)                                   // one repair, then success
        // The latest message carries the date like the desktop's <context> block; the system prompt doesn't.
        val wire = JsonCodec.parseToJsonElement(bodies.last()).obj()["messages"] as JsonArray
        val system = wire.first().obj().s("content")
        val user = wire.last().obj().s("content")
        assertTrue(user.startsWith("<context>\nToday: "))
        assertFalse("no date in the system prompt (cache-stable)", Regex("Today: \\w+day, \\d").containsMatchIn(system))
        assertTrue(system.contains("COMPARISONS") && system.contains("SUB-AGENTS") && system.contains("CURRENT DATE & TIME"))
    }

    @Test fun thePersonaIsTheDesktopsOwnCoreYaml() {
        val yaml = File("../../../namma_agent/personas/core.yaml").readText()
        val p = DevicePersona.parse(yaml)
        assertTrue(p.identity.startsWith("You are {name}, a personal AI assistant"))
        assertEquals("warm, conversational, capable, grounded", p.tone)
        assertTrue(p.dos.any { it.contains("first person") })
        assertTrue(p.donts.any { it.contains("emoji") })
    }

    @Test fun thinkTagsSplitAcrossChunksStayOutOfTheAnswer() {
        val text = StringBuilder(); val think = StringBuilder()
        val s = ThinkSplitter({ text.append(it) }, { think.append(it) })
        listOf("Hi <thi", "nk>plan it", " out</th", "ink> there.").forEach { s.feed(it) }
        s.flush()
        assertEquals("Hi  there.", text.toString())
        assertEquals("plan it out", think.toString())
    }

    @Test fun unfinishedDiagramsWaitForTheirClosingFence() {
        val streaming = parseMarkdown("Here:\n\n```mermaid\ngraph TD; A-->B ▍")
        assertFalse((streaming.last() as MdBlock.Code).closed)
        val done = parseMarkdown("Here:\n\n```mermaid\ngraph TD; A-->B\n```")
        assertTrue((done.last() as MdBlock.Code).closed)
    }

    @Test fun tokenBudgetsAreShown() {
        val m = Msg("a", "assistant", "hi", tokens = 1318, seconds = 1.24, cached = 2000)
        assertEquals("1.2s to first token · 1,318 tokens (+2,000 cached)", turnStats(m, 0))
        assertEquals("1.2s to first token · 1,318 of 20,000 tokens (+2,000 cached)", turnStats(m, 20000))
        assertEquals(null, turnStats(Msg("b", "assistant", "hi"), 0))
        val run = SubRun("r", null, "delegate", "Prices", "", "", "completed", 0, "", 3, "", "", "", emptyList(), "", 1200, 4.0,
            maxTokens = 8000, stepLimit = 12)
        assertEquals("1.2K tokens · budget 8.0K tokens · 12 rounds", runBudgetLine(run))
    }
}
