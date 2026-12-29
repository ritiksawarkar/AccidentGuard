package com.accidentguard.data.sync

import android.os.SystemClock

import com.google.gson.JsonObject
import com.google.gson.JsonParser

import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.HttpUrl.Companion.toHttpUrl

import java.util.concurrent.TimeUnit


object RescueWebSocket {

    private val client = OkHttpClient.Builder()

        .connectTimeout(10, TimeUnit.SECONDS)

        .readTimeout(0, TimeUnit.MILLISECONDS)

        .pingInterval(20, TimeUnit.SECONDS)

        .followRedirects(false)

        .followSslRedirects(false)

        .build()


    private sealed interface Event {

        object Connected : Event

        data class Snapshot(
            val data: JsonObject
        ) : Event

        data class Closed(
            val code: Int
        ) : Event

        object Failed : Event
    }


    private fun parseSnapshot(
        text: String,
        dispatchId: Long,
        allowReplacement: Boolean
    ): JsonObject? {

        if (text.length > 2_000_000) {

            return null
        }

        return runCatching {

            val envelope =
                JsonParser.parseString(text)
                    .asJsonObject

            val event = (
                envelope.get("type")
                    ?: envelope.get("event")
            )?.asString

            if (
                event != "tracking.snapshot" &&
                event != "tracking.update"
            ) {

                return@runCatching null
            }

            val data = (

                envelope.get("data")
                    ?: envelope.get("snapshot")
                    ?: envelope.get("payload")

            )?.takeIf {
                it.isJsonObject
            }?.asJsonObject

                ?: return@runCatching null

            val id =
                data.get("dispatch_id")
                    ?.asString
                    ?.toLongOrNull()

            val requested = data.get("requested_dispatch_id")?.asLong
            if (requested != null && requested != dispatchId) return@runCatching null
            if (id != dispatchId && !(allowReplacement && requested == dispatchId &&
                    id != null && id > dispatchId && data.get("accident_id").asLong > 0)) {

                return@runCatching null
            }

            data

        }.getOrNull()
    }


    suspend fun observe(

        baseUrl: String,

        path: String,

        authorization: String,

        dispatchId: Long,

        validSession: () -> Boolean,

        onSnapshot: (JsonObject) -> Unit,

        onConnection: (Boolean) -> Unit,

        onAccessRejected: () -> Unit

    ) {

        require(dispatchId > 0L)

        require(path.startsWith("/ws/"))

        val endpoint = baseUrl.toHttpUrl()
            .newBuilder()
            .encodedPath(path)
            .query(null)
            .fragment(null)
            .build()

        var retryDelay = 1000L

        try {

            while (

                currentCoroutineContext().isActive &&
                    validSession()

            ) {

                val events =
                    Channel<Event>(capacity = 16)

                var socket: WebSocket? = null

                var rejected = false

                var receivedSnapshot = false

                try {

                    val request = Request.Builder()

                        .url(endpoint)

                        .header(
                            "Authorization",
                            authorization
                        )

                        .build()

                    socket = client.newWebSocket(

                        request,

                        object : WebSocketListener() {

                            private fun offer(
                                event: Event
                            ) {

                                if (
                                    events.trySend(event)
                                        .isFailure
                                ) {

                                    events.close()
                                }
                            }


                            override fun onOpen(

                                webSocket: WebSocket,

                                response: Response

                            ) {

                                offer(Event.Connected)
                            }


                            override fun onMessage(

                                webSocket: WebSocket,

                                text: String

                            ) {

                                val snapshot =
                                    parseSnapshot(
                                        text, dispatchId,
                                        path.startsWith("/ws/users/rescues/") ||
                                            path.startsWith("/ws/hospitals/dispatches/")
                                    )

                                if (snapshot != null) {

                                    offer(
                                        Event.Snapshot(snapshot)
                                    )

                                } else if (text.length < 512 && runCatching {
                                    JsonParser.parseString(text).asJsonObject.get("event").asString
                                }.getOrNull() in setOf("tracking.unavailable", "tracking.authentication_expired")) {
                                    offer(Event.Closed(4404))
                                } else {
                                    offer(Event.Failed)
                                }
                            }


                            override fun onClosing(

                                webSocket: WebSocket,

                                code: Int,

                                reason: String

                            ) {

                                offer(Event.Closed(code))

                                webSocket.close(
                                    code,
                                    null
                                )
                            }


                            override fun onClosed(

                                webSocket: WebSocket,

                                code: Int,

                                reason: String

                            ) {

                                offer(Event.Closed(code))
                            }


                            override fun onFailure(

                                webSocket: WebSocket,

                                t: Throwable,

                                response: Response?

                            ) {

                                val code = response?.code

                                offer(

                                    if (
                                        code == 401 ||
                                        code == 403 ||
                                        code == 404
                                    ) {

                                        Event.Closed(4404)

                                    } else {

                                        Event.Failed
                                    }
                                )
                            }
                        }
                    )

                    var lastSnapshotAt =
                        SystemClock.elapsedRealtime()

                    while (

                        currentCoroutineContext().isActive &&
                            validSession()

                    ) {

                        val event =
                            withTimeoutOrNull(1000L) {

                                events.receiveCatching()
                                    .getOrNull()
                            }

                        if (!validSession()) break

                        when (event) {

                            Event.Connected -> {

                                // A successful handshake
                                // does not mean GPS is live.
                            }

                            is Event.Snapshot -> {

                                onSnapshot(event.data)

                                if (!receivedSnapshot) {

                                    onConnection(true)
                                }

                                receivedSnapshot = true

                                lastSnapshotAt =
                                    SystemClock.elapsedRealtime()

                                retryDelay = 1000L
                            }

                            is Event.Closed -> {

                                if (
                                    event.code in setOf(
                                        4401,
                                        4403,
                                        4404
                                    )
                                ) {

                                    rejected = true

                                    onAccessRejected()
                                }

                                break
                            }

                            Event.Failed -> break

                            null -> Unit
                        }

                        if (

                            SystemClock.elapsedRealtime() -
                                lastSnapshotAt > 18000L

                        ) {

                            break
                        }
                    }

                } catch (e: CancellationException) {

                    throw e

                } catch (_: Exception) {

                    // REST fallback remains available.

                } finally {

                    socket?.cancel()

                    events.close()

                    onConnection(false)
                }

                if (
                    rejected ||
                    !validSession()
                ) break

                delay(retryDelay)

                retryDelay =
                    (retryDelay * 2L)
                        .coerceAtMost(30000L)
            }

        } finally {

            onConnection(false)
        }
    }
}
