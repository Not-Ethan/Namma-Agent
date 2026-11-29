package com.namma.agent.data

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import kotlin.math.min

enum class LinkState { Connecting, Online, Offline, Unauthorized }

/**
 * The one live channel to the server (`/ws`). Every chat's events arrive here,
 * tagged with their session id; screens filter what they need.
 *
 * Reconnects with backoff and resumes from the last event sequence number, so a
 * reply that was streaming while the phone switched networks isn't lost.
 */
open class ChatSocket(private val api: Api) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val _events = MutableSharedFlow<JsonObject>(extraBufferCapacity = 512)
    open val events: SharedFlow<JsonObject> get() = _events
    private val _state = MutableStateFlow(LinkState.Offline)
    open val state: StateFlow<LinkState> get() = _state

    @Volatile private var ws: WebSocket? = null
    @Volatile private var boot: String? = null
    @Volatile private var seq: Long = -1
    @Volatile private var wanted = false
    private var retryJob: Job? = null
    private var attempt = 0

    open fun start() {
        if (wanted) return
        wanted = true
        connect()
    }

    open fun stop() {
        wanted = false
        retryJob?.cancel()
        ws?.close(1000, "bye")
        ws = null
        _state.value = LinkState.Offline
    }

    /** Called when the app returns to the foreground: reconnect right away. */
    open fun nudge() {
        if (!wanted) return
        if (_state.value == LinkState.Offline) {
            retryJob?.cancel(); attempt = 0; connect()
        }
    }

    open fun send(msg: JsonObject): Boolean {
        val socket = ws ?: return false
        return _state.value == LinkState.Online && socket.send(msg.toString())
    }

    private fun connect() {
        if (!wanted) return
        _state.value = LinkState.Connecting
        val req = Request.Builder().url(api.wsUrl()).build()
        ws = api.http.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                attempt = 0
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val msg = runCatching { JsonCodec.parseToJsonElement(text) }.getOrNull() as? JsonObject ?: return
                val type = msg.s("type")
                msg.l("seq", -1).takeIf { it >= 0 }?.let { seq = maxOf(seq, it) }
                when (type) {
                    "hello" -> {
                        val b = msg.s("boot")
                        // Same server boot → replay what we missed; otherwise start live.
                        val from = if (b == boot && seq >= 0) seq else msg.l("seq", 0)
                        boot = b
                        seq = from
                        webSocket.send(jsonOf("type" to "resume", "from_seq" to from, "boot" to b).toString())
                        _state.value = LinkState.Online
                    }
                    "resync_required" -> {
                        boot = msg.s("boot"); seq = msg.l("seq", 0)
                        _events.tryEmit(msg)
                    }
                    "pong" -> Unit
                    else -> _events.tryEmit(msg)
                }
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(code, reason)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (code == 4401) {
                    _state.value = LinkState.Unauthorized
                    wanted = false
                    return
                }
                scheduleRetry()
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (response?.code == 401 || response?.code == 403) {
                    _state.value = LinkState.Unauthorized
                    wanted = false
                    return
                }
                scheduleRetry()
            }
        })
    }

    private fun scheduleRetry() {
        ws = null
        if (!wanted) { _state.value = LinkState.Offline; return }
        _state.value = LinkState.Offline
        retryJob?.cancel()
        retryJob = scope.launch {
            val wait = min(30_000L, 800L * (1L shl min(attempt, 6)))
            attempt++
            delay(wait)
            connect()
        }
    }
}
