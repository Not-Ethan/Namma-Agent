package com.namma.agent.device

import com.namma.agent.data.JsonCodec
import com.namma.agent.data.a
import com.namma.agent.data.i
import com.namma.agent.data.jsonOf
import com.namma.agent.data.o
import com.namma.agent.data.obj
import com.namma.agent.data.objs
import com.namma.agent.data.s
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.util.UUID
import java.util.concurrent.TimeUnit

// The phone talks to the model provider directly — the same "brain is an API
// call" design as the desktop/server agent, so no computer or VPS is needed.

data class ToolCall(val id: String, val name: String, val args: JsonObject)

/** A provider-neutral chat message. */
data class ChatMsg(
    val role: String,                       // user | assistant | tool
    val text: String = "",
    val toolCalls: List<ToolCall> = emptyList(),
    val toolCallId: String = "",
    val toolName: String = "",
)

data class ToolSpec(val name: String, val description: String, val parameters: JsonObject)

data class LlmResult(val text: String, val toolCalls: List<ToolCall>, val inputTokens: Int = 0, val outputTokens: Int = 0)

open class LlmException(message: String) : IOException(message)

/** HTTP 429: the provider says when to try again (Retry-After or "try again in 4.4s"). */
class LlmRateLimited(message: String, val waitSeconds: Double) : LlmException(message)

/** One provider preset for the setup screen (endpoints match namma_agent/core/providers/catalog.py). */
data class ProviderPreset(val id: String, val label: String, val type: String, val baseUrl: String, val keyUrl: String, val needsKey: Boolean = true)

val PROVIDER_PRESETS = listOf(
    ProviderPreset("anthropic", "Anthropic (Claude)", "anthropic", "https://api.anthropic.com", "https://console.anthropic.com/settings/keys"),
    ProviderPreset("openai", "OpenAI", "openai_compat", "https://api.openai.com/v1", "https://platform.openai.com/api-keys"),
    ProviderPreset("google", "Google (Gemini)", "google", "https://generativelanguage.googleapis.com/v1beta", "https://aistudio.google.com/apikey"),
    ProviderPreset("openrouter", "OpenRouter (many models, one key)", "openai_compat", "https://openrouter.ai/api/v1", "https://openrouter.ai/keys"),
    ProviderPreset("groq", "Groq (very fast)", "openai_compat", "https://api.groq.com/openai/v1", "https://console.groq.com/keys"),
    ProviderPreset("deepseek", "DeepSeek", "openai_compat", "https://api.deepseek.com/v1", "https://platform.deepseek.com/api_keys"),
    ProviderPreset("mistral", "Mistral", "openai_compat", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys"),
    ProviderPreset("xai", "xAI (Grok)", "openai_compat", "https://api.x.ai/v1", "https://console.x.ai"),
    ProviderPreset("opencode", "OpenCode Zen", "openai_compat", "https://opencode.ai/zen/v1", "https://opencode.ai/auth"),
    ProviderPreset("custom", "Other (OpenAI-compatible URL)", "openai_compat", "", "", needsKey = false),
)

/** A model the on-device agent can use. The key is sealed with the Android Keystore. */
data class ModelProfile(
    val id: String, val label: String, val provider: String, val type: String,
    val baseUrl: String, val model: String, val keyEnc: String,
) {
    fun toJson(keySet: Boolean) = jsonOf("id" to id, "label" to label.ifBlank { model }, "provider" to provider, "type" to type,
        "base_url" to baseUrl, "model" to model, "key_set" to keySet)

    fun store() = jsonOf("id" to id, "label" to label, "provider" to provider, "type" to type, "base_url" to baseUrl,
        "model" to model, "key_enc" to keyEnc)

    companion object {
        fun from(o: JsonObject) = ModelProfile(o.s("id"), o.s("label"), o.s("provider"), o.s("type").ifBlank { "openai_compat" },
            o.s("base_url").trimEnd('/'), o.s("model"), o.s("key_enc"))
    }
}

class LlmClient(private val http: OkHttpClient = DEFAULT_HTTP) {

    /**
     * One model call. A rate limit (free tiers allow a few thousand tokens a
     * minute) is waited out and retried — up to [MAX_RETRIES] times, never more
     * than 30 s at a time — instead of failing the turn. [onWait] says so.
     */
    suspend fun generate(
        profile: ModelProfile, apiKey: String, system: String, messages: List<ChatMsg>, tools: List<ToolSpec>,
        onWait: (Double) -> Unit = {}, onThinking: (String) -> Unit = {}, onToken: (String) -> Unit,
    ): LlmResult = withContext(Dispatchers.IO) {
        var attempt = 0
        while (true) {
            try {
                return@withContext when (profile.type) {
                    "anthropic" -> anthropic(profile, apiKey, system, messages, tools, onToken)
                    "google" -> gemini(profile, apiKey, system, messages, tools, onToken)
                    else -> openAi(profile, apiKey, system, messages, tools, onToken, onThinking)
                }
            } catch (e: LlmRateLimited) {
                // A daily cap ("try again in 3m") won't clear in a reasonable wait: say so now.
                if (e.waitSeconds > 60) throw LlmException("This model's limit for now is used up (the provider says try again in " +
                    "${(e.waitSeconds / 60).toInt()} min). Pick another model from the composer, or wait.")
                if (++attempt > MAX_RETRIES) throw e
                val wait = e.waitSeconds.coerceIn(1.0, 30.0) + 0.5 * attempt
                onWait(wait)
                kotlinx.coroutines.delay((wait * 1000).toLong())
            }
        }
        @Suppress("UNREACHABLE_CODE") error("unreachable")
    }

    /** Model ids the provider offers for this key (for the setup screen's picker). */
    suspend fun listModels(type: String, baseUrl: String, apiKey: String): List<String> = withContext(Dispatchers.IO) {
        val base = baseUrl.trimEnd('/')
        val req = when (type) {
            "anthropic" -> Request.Builder().url("$base/v1/models?limit=100").header("x-api-key", apiKey).header("anthropic-version", ANTHROPIC_VERSION)
            "google" -> Request.Builder().url("$base/models?pageSize=200").header("x-goog-api-key", apiKey)
            else -> Request.Builder().url("$base/models").apply { if (apiKey.isNotBlank()) header("Authorization", "Bearer $apiKey") }
        }.get().build()
        http.newCall(req).execute().use { resp ->
            val body = checked(resp)
            when (type) {
                "google" -> body.objs("models").filter { m -> m.a("supportedGenerationMethods").any { (it as? JsonPrimitive)?.content == "generateContent" } }
                    .map { it.s("name").removePrefix("models/") }
                else -> body.objs("data").map { it.s("id") }
            }.filter { it.isNotBlank() }.sorted()
        }
    }

    // ── OpenAI-compatible (OpenAI, OpenRouter, Groq, DeepSeek, Mistral, local servers…) ──

    private suspend fun openAi(
        p: ModelProfile, key: String, system: String, messages: List<ChatMsg>, tools: List<ToolSpec>,
        onToken: (String) -> Unit, onThinking: (String) -> Unit = {},
    ): LlmResult {
        val wire = buildList {
            if (system.isNotBlank()) add(jsonOf("role" to "system", "content" to system))
            for (m in messages) add(when (m.role) {
                "tool" -> jsonOf("role" to "tool", "tool_call_id" to m.toolCallId, "content" to m.text)
                "assistant" -> if (m.toolCalls.isEmpty()) jsonOf("role" to "assistant", "content" to m.text) else jsonOf(
                    "role" to "assistant", "content" to m.text.ifBlank { null },
                    "tool_calls" to m.toolCalls.map { tc -> jsonOf("id" to tc.id, "type" to "function",
                        "function" to jsonOf("name" to tc.name, "arguments" to tc.args.toString())) })
                else -> jsonOf("role" to "user", "content" to m.text)
            })
        }
        val body = openAiBody(p, wire, tools)
        val text = StringBuilder()
        val split = ThinkSplitter(onText = { text.append(it); onToken(it) }, onThink = onThinking)
        val calls = sortedMapOf<Int, Triple<StringBuilder, StringBuilder, StringBuilder>>()   // index → (id, name, args)
        var inTok = 0; var outTok = 0
        // The desktop provider's adaptive repair (core/providers/openai_compat.py): a 400 that
        // names a parameter this model/endpoint won't take is fixed and retried at once —
        // e.g. gpt-5.6 refusing tools unless reasoning_effort is "none" (seen on the phone).
        var resp: Response
        var repairs = 0
        while (true) {
            resp = http.newCall(Request.Builder().url("${p.baseUrl.trimEnd('/')}/chat/completions")
                .apply { if (key.isNotBlank()) header("Authorization", "Bearer $key") }
                .header("Accept", "text/event-stream")
                .post(JsonObject(body).toString().toRequestBody(JSON)).build()).execute()
            if (resp.code == 400 || resp.code == 422) {
                val err = resp.body?.string().orEmpty()
                resp.close()
                if (repairs++ < 4 && repairParams(body, err.lowercase())) continue
                fail(resp.code, err, null)
            }
            break
        }
        resp.use { r ->
            if (!r.isSuccessful) checked(r)
            val ctype = r.header("Content-Type").orEmpty()
            if (!ctype.contains("event-stream")) {
                // A server that ignored stream=true: one JSON reply.
                val o = JsonCodec.parseToJsonElement(r.body?.string().orEmpty()).obj()
                val msg = o.a("choices").firstOrNull().obj().o("message")
                (msg.s("reasoning_content").ifEmpty { msg.s("reasoning") }).takeIf { it.isNotEmpty() }?.let(onThinking)
                msg.s("content").takeIf { it.isNotEmpty() }?.let { split.feed(it) }
                msg.objs("tool_calls").forEachIndexed { idx, tc ->
                    calls[idx] = Triple(StringBuilder(tc.s("id")), StringBuilder(tc.o("function").s("name")), StringBuilder(tc.o("function").s("arguments")))
                }
                inTok = o.o("usage").i("prompt_tokens"); outTok = o.o("usage").i("completion_tokens")
            } else sse(r) { data ->
                if (data == "[DONE]") return@sse
                val o = runCatching { JsonCodec.parseToJsonElement(data).obj() }.getOrNull() ?: return@sse
                if (o.containsKey("error")) throw LlmException(o.o("error").s("message").ifBlank { o.s("error") })
                o.o("usage").takeIf { it.isNotEmpty() }?.let { inTok = it.i("prompt_tokens"); outTok = it.i("completion_tokens") }
                val delta = o.a("choices").firstOrNull().obj().o("delta")
                // Reasoning models send their thinking separately (DeepSeek-R1, gpt-oss, Qwen…):
                // it belongs in the Thinking section, never in the answer.
                (delta.s("reasoning_content").ifEmpty { delta.s("reasoning") }).takeIf { it.isNotEmpty() }?.let(onThinking)
                delta.s("content").takeIf { it.isNotEmpty() }?.let { split.feed(it) }
                delta.objs("tool_calls").forEach { tc ->
                    val idx = tc.i("index", calls.size)
                    val slot = calls.getOrPut(idx) { Triple(StringBuilder(), StringBuilder(), StringBuilder()) }
                    tc.s("id").takeIf { it.isNotEmpty() }?.let { slot.first.setLength(0); slot.first.append(it) }
                    tc.o("function").s("name").takeIf { it.isNotEmpty() }?.let { slot.second.append(it) }
                    tc.o("function").s("arguments").takeIf { it.isNotEmpty() }?.let { slot.third.append(it) }
                }
            }
        }
        split.flush()
        val toolCalls = calls.values.filter { it.second.isNotBlank() }.map { (id, name, args) ->
            ToolCall(id.toString().ifBlank { "call_" + UUID.randomUUID().toString().take(8) }, name.toString(), parseArgs(args.toString()))
        }
        return LlmResult(text.toString(), toolCalls, inTok, outTok)
    }

    // ── Anthropic Messages API ───────────────────────────────────────────────

    private suspend fun anthropic(p: ModelProfile, key: String, system: String, messages: List<ChatMsg>, tools: List<ToolSpec>, onToken: (String) -> Unit): LlmResult {
        val wire = mutableListOf<JsonObject>()
        val pendingResults = mutableListOf<JsonObject>()
        fun flushResults() { if (pendingResults.isNotEmpty()) { wire += jsonOf("role" to "user", "content" to pendingResults.toList()); pendingResults.clear() } }
        for (m in messages) when (m.role) {
            // Tool results go back in ONE user message, in call order.
            "tool" -> pendingResults += jsonOf("type" to "tool_result", "tool_use_id" to m.toolCallId, "content" to m.text.ifBlank { "(no output)" })
            "assistant" -> {
                flushResults()
                val blocks = buildList {
                    if (m.text.isNotBlank()) add(jsonOf("type" to "text", "text" to m.text))
                    m.toolCalls.forEach { add(jsonOf("type" to "tool_use", "id" to it.id, "name" to it.name, "input" to it.args)) }
                }
                if (blocks.isNotEmpty()) wire += jsonOf("role" to "assistant", "content" to blocks)
            }
            else -> { flushResults(); wire += jsonOf("role" to "user", "content" to m.text.ifBlank { "(empty)" }) }
        }
        flushResults()
        val body = jsonOf("model" to p.model, "max_tokens" to MAX_OUTPUT_TOKENS, "temperature" to TEMPERATURE, "system" to system, "messages" to wire, "stream" to true,
            "tools" to tools.map { jsonOf("name" to it.name, "description" to it.description, "input_schema" to it.parameters) })
        val req = Request.Builder().url("${p.baseUrl.trimEnd('/')}/v1/messages")
            .header("x-api-key", key).header("anthropic-version", ANTHROPIC_VERSION).header("Accept", "text/event-stream")
            .post(body.toString().toRequestBody(JSON)).build()
        val text = StringBuilder()
        val blocks = sortedMapOf<Int, Triple<String, String, StringBuilder>>()   // index → (id, name, json)
        var inTok = 0; var outTok = 0
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) checked(resp)
            sse(resp) { data ->
                val o = runCatching { JsonCodec.parseToJsonElement(data).obj() }.getOrNull() ?: return@sse
                when (o.s("type")) {
                    "message_start" -> inTok = o.o("message").o("usage").i("input_tokens")
                    "content_block_start" -> {
                        val cb = o.o("content_block")
                        if (cb.s("type") == "tool_use") blocks[o.i("index")] = Triple(cb.s("id"), cb.s("name"), StringBuilder())
                    }
                    "content_block_delta" -> {
                        val d = o.o("delta")
                        when (d.s("type")) {
                            "text_delta" -> d.s("text").takeIf { it.isNotEmpty() }?.let { text.append(it); onToken(it) }
                            "input_json_delta" -> blocks[o.i("index")]?.third?.append(d.s("partial_json"))
                        }
                    }
                    "message_delta" -> outTok = o.o("usage").i("output_tokens", outTok)
                    "error" -> throw LlmException(o.o("error").s("message").ifBlank { "The model returned an error." })
                }
            }
        }
        return LlmResult(text.toString(), blocks.values.map { (id, name, json) -> ToolCall(id, name, parseArgs(json.toString())) }, inTok, outTok)
    }

    // ── Google Gemini ────────────────────────────────────────────────────────

    private suspend fun gemini(p: ModelProfile, key: String, system: String, messages: List<ChatMsg>, tools: List<ToolSpec>, onToken: (String) -> Unit): LlmResult {
        val contents = mutableListOf<JsonObject>()
        val results = mutableListOf<JsonObject>()
        fun flush() { if (results.isNotEmpty()) { contents += jsonOf("role" to "user", "parts" to results.toList()); results.clear() } }
        for (m in messages) when (m.role) {
            "tool" -> results += jsonOf("functionResponse" to jsonOf("name" to m.toolName, "response" to jsonOf("content" to m.text)))
            "assistant" -> {
                flush()
                val parts = buildList {
                    if (m.text.isNotBlank()) add(jsonOf("text" to m.text))
                    m.toolCalls.forEach { add(jsonOf("functionCall" to jsonOf("name" to it.name, "args" to it.args))) }
                }
                if (parts.isNotEmpty()) contents += jsonOf("role" to "model", "parts" to parts)
            }
            else -> { flush(); contents += jsonOf("role" to "user", "parts" to listOf(jsonOf("text" to m.text.ifBlank { "(empty)" }))) }
        }
        flush()
        val body = jsonOf(
            "systemInstruction" to jsonOf("parts" to listOf(jsonOf("text" to system))),
            "generationConfig" to jsonOf("temperature" to TEMPERATURE, "maxOutputTokens" to MAX_OUTPUT_TOKENS),
            "contents" to contents,
            "tools" to if (tools.isEmpty()) emptyList() else listOf(jsonOf("functionDeclarations" to tools.map {
                jsonOf("name" to it.name, "description" to it.description, "parameters" to it.parameters) })),
        )
        val req = Request.Builder().url("${p.baseUrl.trimEnd('/')}/models/${p.model}:generateContent")
            .header("x-goog-api-key", key).post(body.toString().toRequestBody(JSON)).build()
        http.newCall(req).execute().use { resp ->
            val o = checked(resp)
            val parts = o.a("candidates").firstOrNull().obj().o("content").objs("parts")
            val text = parts.joinToString("") { it.s("text") }
            if (text.isNotEmpty()) onToken(text)
            val calls = parts.mapNotNull { it["functionCall"] as? JsonObject }.map {
                ToolCall("call_" + UUID.randomUUID().toString().take(8), it.s("name"), it.o("args"))
            }
            val usage = o.o("usageMetadata")
            if (text.isEmpty() && calls.isEmpty()) {
                val reason = o.a("candidates").firstOrNull().obj().s("finishReason").ifBlank { o.o("promptFeedback").s("blockReason") }
                if (reason.isNotBlank() && reason != "STOP") throw LlmException("Gemini stopped without an answer ($reason).")
            }
            return LlmResult(text, calls, usage.i("promptTokenCount"), usage.i("candidatesTokenCount"))
        }
    }

    // ── plumbing ─────────────────────────────────────────────────────────────

    /** Server-sent events: calls [onData] with each `data:` payload. Stops on cancellation. */
    private suspend fun sse(resp: Response, onData: (String) -> Unit) {
        val source = resp.body?.source() ?: return
        val data = StringBuilder()
        while (true) {
            currentCoroutineContext().ensureActive()
            val line = source.readUtf8Line() ?: break
            when {
                line.startsWith("data:") -> { if (data.isNotEmpty()) data.append('\n'); data.append(line.removePrefix("data:").trimStart()) }
                line.isEmpty() -> { if (data.isNotEmpty()) { onData(data.toString()); data.setLength(0) } }
            }
        }
        if (data.isNotEmpty()) onData(data.toString())
    }

    private fun checked(resp: Response): JsonObject {
        val text = resp.body?.string().orEmpty()
        val json = runCatching { JsonCodec.parseToJsonElement(text) }.getOrNull()
        if (resp.isSuccessful) return (json as? JsonObject) ?: jsonOf("data" to (json as? JsonArray ?: JsonArray(emptyList())))
        fail(resp.code, text, resp.header("Retry-After"))
    }

    /** A provider error → a message a person can act on (and a wait for rate limits). */
    private fun fail(code: Int, text: String, retryAfter: String?): Nothing {
        val json = runCatching { JsonCodec.parseToJsonElement(text) }.getOrNull()
        val o = json.obj()
        val err = o["error"]
        val msg = when (err) {
            is JsonObject -> err.s("message")
            is JsonPrimitive -> err.content
            else -> o.s("message").ifBlank { o.s("detail") }
        }.ifBlank { text.take(200) }
        if (code == 429) {
            val wait = retryAfter?.toDoubleOrNull()
                ?: Regex("""(?i)try again in (?:(\d+)m)?([\d.]+)s""").find(msg)?.let { m ->
                    (m.groupValues[1].toDoubleOrNull() ?: 0.0) * 60 + (m.groupValues[2].toDoubleOrNull() ?: 0.0)
                } ?: 5.0
            throw LlmRateLimited("The provider is rate-limiting this key ($msg). Wait a moment or pick another model.", wait)
        }
        throw LlmException(when (code) {
            401, 403 -> "The provider refused the API key ($msg). Check it in Settings → Model."
            404 -> "The provider doesn't know that model or address ($msg)."
            else -> "The model provider answered HTTP $code: $msg"
        })
    }

    private fun parseArgs(raw: String): JsonObject =
        if (raw.isBlank()) JsonObject(emptyMap()) else runCatching { JsonCodec.parseToJsonElement(raw).obj() }.getOrDefault(JsonObject(emptyMap()))

    companion object {
        /** The desktop's defaults (config.yaml provider: temperature 0.3, max_tokens 8192). */
        const val TEMPERATURE = 0.3
        const val MAX_OUTPUT_TOKENS = 8192

        private fun isReasoningModel(model: String): Boolean {
            val m = model.lowercase()
            return m.startsWith("o1") || m.startsWith("o3") || m.startsWith("o4") || "/o1" in m || "/o3" in m || "/o4" in m
        }

        /** Same rules as openai_compat.py: what each model family accepts on /chat/completions. */
        fun isTemperatureRestricted(model: String): Boolean =
            isReasoningModel(model) || model.lowercase().let { it.startsWith("gpt-5.6") || "5.6-" in it }

        fun prefersMaxCompletionTokens(model: String, baseUrl: String): Boolean =
            isReasoningModel(model) || model.lowercase().let { it.startsWith("gpt-5") || it.startsWith("gpt-6") } || "api.openai.com" in baseUrl

        fun needsReasoningEffortNoneForTools(model: String): Boolean = model.lowercase().let { it.startsWith("gpt-5.6") || "5.6-" in it }

        fun openAiBody(p: ModelProfile, wire: List<JsonObject>, tools: List<ToolSpec>): LinkedHashMap<String, JsonElement> {
            val body = linkedMapOf<String, JsonElement>("model" to JsonPrimitive(p.model), "messages" to JsonArray(wire), "stream" to JsonPrimitive(true))
            body[if (prefersMaxCompletionTokens(p.model, p.baseUrl)) "max_completion_tokens" else "max_tokens"] = JsonPrimitive(MAX_OUTPUT_TOKENS)
            if (!isTemperatureRestricted(p.model)) body["temperature"] = JsonPrimitive(TEMPERATURE)
            if (tools.isNotEmpty()) {
                body["tools"] = JsonArray(tools.map { t -> jsonOf("type" to "function",
                    "function" to jsonOf("name" to t.name, "description" to t.description, "parameters" to t.parameters)) })
                if (needsReasoningEffortNoneForTools(p.model)) body["reasoning_effort"] = JsonPrimitive("none")
            }
            return body
        }

        /** Fix the parameter a 400 names; true when something changed (then retry). */
        fun repairParams(body: LinkedHashMap<String, JsonElement>, err: String): Boolean {
            var changed = false
            val unsupported = "unsupported" in err || "support" in err
            if ("max_tokens" in err && ("max_completion_tokens" in err || unsupported) && "max_tokens" in body) {
                body["max_completion_tokens"] = body.remove("max_tokens")!!; changed = true
            } else if ("max_completion_tokens" in err && unsupported && "max_completion_tokens" in body) {
                body["max_tokens"] = body.remove("max_completion_tokens")!!; changed = true
            }
            if ("temperature" in err && (unsupported || "default" in err || "invalid" in err) && "temperature" in body) {
                body.remove("temperature"); changed = true
            }
            if ("reasoning_effort" in err && ("none" in err || "set reasoning_effort" in err || unsupported) &&
                (body["reasoning_effort"] as? JsonPrimitive)?.content != "none") {
                body["reasoning_effort"] = JsonPrimitive("none"); changed = true
            }
            return changed
        }

        const val ANTHROPIC_VERSION = "2023-06-01"
        const val MAX_RETRIES = 4
        private val JSON = "application/json; charset=utf-8".toMediaType()
        val DEFAULT_HTTP: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(20, TimeUnit.SECONDS).readTimeout(180, TimeUnit.SECONDS).writeTimeout(60, TimeUnit.SECONDS)
            .build()
    }
}

/**
 * Routes inline `<think>…</think>` reasoning (Qwen, DeepSeek, Nemotron on some hosts)
 * to the Thinking section and the rest to the answer, even when a tag is split
 * across stream chunks — like the desktop's splitter in openai_compat.py.
 */
class ThinkSplitter(private val onText: (String) -> Unit, private val onThink: (String) -> Unit) {
    private val buf = StringBuilder()
    private var inThink = false

    fun feed(chunk: String) {
        buf.append(chunk)
        while (buf.isNotEmpty()) {
            val tag = if (inThink) "</think>" else "<think>"
            val at = buf.indexOf(tag)
            if (at >= 0) {
                emit(buf.substring(0, at))
                buf.delete(0, at + tag.length)
                inThink = !inThink
                continue
            }
            // Keep a possible partial tag at the end for the next chunk.
            var keep = 0
            for (k in minOf(tag.length - 1, buf.length) downTo 1) if (tag.startsWith(buf.substring(buf.length - k))) { keep = k; break }
            emit(buf.substring(0, buf.length - keep))
            buf.delete(0, buf.length - keep)
            break
        }
    }

    fun flush() { if (buf.isNotEmpty()) { emit(buf.toString()); buf.setLength(0) } }

    private fun emit(s: String) { if (s.isNotEmpty()) (if (inThink) onThink else onText)(s) }
}
