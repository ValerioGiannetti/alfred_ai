package com.alfred.app.net

import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.TimeUnit
import kotlin.math.min
import kotlin.random.Random

enum class ConnectionState { DISCONNECTED, CONNECTING, CONNECTED }

/**
 * Client WebSocket (wss) con:
 *  - riconnessione automatica con backoff esponenziale + jitter
 *  - coda dei messaggi in uscita mentre si è offline
 *  - ping/keep-alive a livello di protocollo WS (OkHttp)
 */
class AlfredSocket {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .build()

    private val _state = MutableStateFlow(ConnectionState.DISCONNECTED)
    val state: StateFlow<ConnectionState> = _state.asStateFlow()

    private val _incoming = MutableSharedFlow<Envelope>(extraBufferCapacity = 128)
    val incoming: SharedFlow<Envelope> = _incoming.asSharedFlow()

    private val outbox = ConcurrentLinkedQueue<String>()
    private val lock = Any()

    private var ws: WebSocket? = null
    private var url: String = ""
    private var token: String = ""
    private var generation = 0
    private var attempt = 0
    private var reconnectJob: Job? = null

    fun connect(url: String, token: String) = synchronized(lock) {
        this.url = url.trim()
        this.token = token.trim()
        attempt = 0
        reconnectJob?.cancel()
        ws?.close(1000, "reconfigure")
        ws = null
        open()
    }

    fun reconnectNow() = synchronized(lock) {
        attempt = 0
        reconnectJob?.cancel()
        ws?.cancel()
        ws = null
        open()
    }

    /** Invia subito se connesso, altrimenti accoda. Ritorna true se inviato ora. */
    fun send(envelope: Envelope): Boolean {
        val text = AlfredJson.encodeToString(Envelope.serializer(), envelope)
        val socket = synchronized(lock) { ws.takeIf { _state.value == ConnectionState.CONNECTED } }
        if (socket != null && socket.send(text)) return true
        if (outbox.size >= MAX_OUTBOX) outbox.poll()
        outbox.add(text)
        return false
    }

    private fun open() {
        val target = url
        if (!target.startsWith("wss://") && !target.startsWith("ws://")) {
            Log.w(TAG, "URL non valido: $target")
            _state.value = ConnectionState.DISCONNECTED
            return
        }
        val request = try {
            Request.Builder().url(target).apply {
                if (token.isNotEmpty()) header("Authorization", "Bearer $token")
            }.build()
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "URL non valido", e)
            _state.value = ConnectionState.DISCONNECTED
            return
        }
        val gen = ++generation
        _state.value = ConnectionState.CONNECTING
        ws = client.newWebSocket(request, Listener(gen))
    }

    private fun scheduleReconnect() = synchronized(lock) {
        reconnectJob?.cancel()
        val backoff = min(MAX_BACKOFF_MS, BASE_BACKOFF_MS * (1L shl min(attempt, 6)))
        val wait = backoff + Random.nextLong(0, 500)
        attempt++
        reconnectJob = scope.launch {
            delay(wait)
            synchronized(lock) { open() }
        }
    }

    private fun flushOutbox(socket: WebSocket) {
        while (true) {
            val next = outbox.peek() ?: break
            if (!socket.send(next)) break
            outbox.poll()
        }
    }

    private inner class Listener(private val gen: Int) : WebSocketListener() {
        private fun current() = gen == generation

        override fun onOpen(webSocket: WebSocket, response: Response) {
            if (!current()) return
            attempt = 0
            _state.value = ConnectionState.CONNECTED
            flushOutbox(webSocket)
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            if (!current()) return
            runCatching { AlfredJson.decodeFromString(Envelope.serializer(), text) }
                .onSuccess { _incoming.tryEmit(it) }
                .onFailure { Log.w(TAG, "Frame non valido: $text", it) }
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(1000, null)
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            if (!current()) return
            _state.value = ConnectionState.DISCONNECTED
            if (code != 4401) scheduleReconnect() // 4401 = non autorizzato: inutile riprovare
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            if (!current()) return
            Log.w(TAG, "WebSocket failure: ${t.message}")
            _state.value = ConnectionState.DISCONNECTED
            scheduleReconnect()
        }
    }

    companion object {
        private const val TAG = "AlfredSocket"
        private const val BASE_BACKOFF_MS = 1_000L
        private const val MAX_BACKOFF_MS = 30_000L
        private const val MAX_OUTBOX = 100
    }
}
