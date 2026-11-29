package com.namma.agent.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiException(val status: Int, message: String) : IOException(message)

/** Friendly one-liner for a failure, for snackbars and error states. */
fun Throwable.friendly(): String = when (this) {
    is ApiException -> when (status) {
        401 -> "This device isn't linked any more. Pair it again."
        403 -> message ?: "Not allowed from a linked device."
        404 -> "Not found on the server."
        413 -> "That file is too large for the server."
        429 -> message ?: "Too many attempts — wait a minute."
        in 500..599 -> "The server hit an error (${status})."
        else -> message ?: "Request failed ($status)."
    }
    is java.net.UnknownHostException -> "Can't find that server. Check the address."
    is java.net.ConnectException -> "Can't reach the server. Is it running and reachable from this phone?"
    is java.net.SocketTimeoutException -> "The server took too long to answer."
    is javax.net.ssl.SSLException -> "Secure connection failed (${message ?: "TLS error"})."
    else -> message ?: javaClass.simpleName
}

/** Normalises what people type: adds http(s)://, trims slashes. */
fun normalizeServerUrl(raw: String): String {
    var u = raw.trim().trimEnd('/')
    if (u.isEmpty()) return u
    if (!u.startsWith("http://") && !u.startsWith("https://")) {
        val hostPart = u.substringBefore('/').substringBefore(':')
        val isLocal = hostPart.matches(Regex("""\d+\.\d+\.\d+\.\d+""")) || hostPart == "localhost" ||
            hostPart.endsWith(".local") || hostPart.endsWith(".lan")
        u = (if (isLocal) "http://" else "https://") + u
    }
    return u
}

/**
 * REST client for one linked Namma Agent instance. Open so the on-device agent
 * ([com.namma.agent.device.DeviceApi]) can answer the same calls in-process.
 */
open class Api(val baseUrl: String, internal val token: String) {

    val http: OkHttpClient = shared.newBuilder()
        .addInterceptor { chain ->
            val req = chain.request()
            if (token.isNotEmpty() && req.url.toString().startsWith(baseUrl)) {
                chain.proceed(req.newBuilder().header("Authorization", "Bearer $token").build())
            } else chain.proceed(req)
        }
        .build()

    open fun url(path: String): String =
        if (path.startsWith("http://") || path.startsWith("https://")) path else baseUrl + path

    fun wsUrl(): String {
        val ws = baseUrl.replaceFirst("https://", "wss://").replaceFirst("http://", "ws://")
        return if (token.isEmpty()) "$ws/ws" else "$ws/ws?token=$token"
    }

    open suspend fun get(path: String): JsonObject = call(Request.Builder().url(url(path)).get().build())

    open suspend fun post(path: String, body: JsonElement? = null): JsonObject =
        call(Request.Builder().url(url(path)).post(jsonBody(body)).build())

    open suspend fun patch(path: String, body: JsonElement? = null): JsonObject =
        call(Request.Builder().url(url(path)).patch(jsonBody(body)).build())

    open suspend fun delete(path: String): JsonObject = call(Request.Builder().url(url(path)).delete().build())

    open suspend fun upload(path: String, fileName: String, mime: String, bytes: ByteArray): JsonObject {
        val part = bytes.toRequestBody(mime.toMediaType())
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("file", fileName, part).build()
        return call(Request.Builder().url(url(path)).post(body).build(), longTimeout = true)
    }

    private fun jsonBody(body: JsonElement?): RequestBody =
        (body?.toString() ?: "{}").toRequestBody(JSON)

    private suspend fun call(req: Request, longTimeout: Boolean = false): JsonObject = withContext(Dispatchers.IO) {
        val client = if (longTimeout) http.newBuilder().readTimeout(10, TimeUnit.MINUTES).build() else http
        client.newCall(req).execute().use { resp -> parse(resp) }
    }

    companion object {
        val JSON = "application/json; charset=utf-8".toMediaType()

        val shared: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(180, TimeUnit.SECONDS)
            .writeTimeout(120, TimeUnit.SECONDS)
            .pingInterval(25, TimeUnit.SECONDS)
            .retryOnConnectionFailure(true)
            .build()

        fun parse(resp: Response): JsonObject {
            val text = resp.body?.string().orEmpty()
            val parsed = runCatching { JsonCodec.parseToJsonElement(text) }
            val json = parsed.getOrNull()
            if (resp.isSuccessful && json == null && text.isNotBlank()) {
                // A proxy login page, a captive portal, or a broken reply — say so, don't show "empty".
                throw ApiException(resp.code, "The server sent an unexpected reply (${parsed.exceptionOrNull()?.message?.take(120)}).")
            }
            if (!resp.isSuccessful) {
                val o = json.obj()
                val msg = o.s("error").ifBlank { o.s("detail") }.ifBlank { resp.message }
                throw ApiException(resp.code, msg)
            }
            return when (json) {
                is JsonObject -> json
                null -> JsonObject(emptyMap())
                else -> jsonOf("items" to json)
            }
        }

        /** Unauthenticated probe: is this a Namma Agent server, and does it need pairing? */
        suspend fun probe(baseUrl: String, timeoutMs: Long = 0): JsonObject = withContext(Dispatchers.IO) {
            val u = "$baseUrl/api/gateway/info".toHttpUrlOrNull() ?: throw IOException("That isn't a valid address.")
            val client = if (timeoutMs > 0) shared.newBuilder().callTimeout(timeoutMs, TimeUnit.MILLISECONDS)
                .connectTimeout(timeoutMs, TimeUnit.MILLISECONDS).build() else shared
            client.newCall(Request.Builder().url(u).get().build()).execute().use { parse(it) }
        }

        /** Redeem a pairing code for this device's own key. */
        suspend fun pair(baseUrl: String, code: String, name: String, appVersion: String): JsonObject =
            withContext(Dispatchers.IO) {
                val body = jsonOf("code" to code, "name" to name, "platform" to "android", "app_version" to appVersion)
                val req = Request.Builder().url("$baseUrl/api/devices/pair")
                    .post(body.toString().toRequestBody(JSON)).build()
                shared.newCall(req).execute().use { parse(it) }
            }
    }
}
