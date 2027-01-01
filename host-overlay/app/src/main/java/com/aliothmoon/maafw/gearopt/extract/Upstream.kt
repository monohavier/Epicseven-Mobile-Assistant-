package com.aliothmoon.maafw.gearopt.extract

import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.LinkedBlockingQueue
import kotlin.concurrent.thread

/** v0.3.14. The server's side of one connection, on its own two threads: one writes what the app sent, one reads what
 *  the server answers. The relay's thread only looks at [connected], [refused] and [ended], takes from [received], and
 *  puts bytes into [send]. */
interface Upstream : AutoCloseable {
    val connected: Boolean
    val refused: Boolean
    val ended: Boolean
    val received: LinkedBlockingQueue<ByteArray>

    fun send(data: ByteArray)

    /** The app's FIN: nothing more will be sent. */
    fun shutdownOutput()

    override fun close()
}

/** Where the relay's sockets come from. The app protects each before it connects, so it does not return into the tun. */
interface Sockets {
    fun stream(host: ByteArray, port: Int): Upstream
    fun datagram(): DatagramSocket
}

/** An [Upstream] over a TCP socket to a fixed address; what the app uses, and the tests' peer on the loopback. */
class SocketUpstream(private val host: ByteArray, private val port: Int, private val protect: (Socket) -> Unit) : Upstream {
    companion object {
        const val CONNECT_TIMEOUT = 15_000
        const val READ_BUFFER = 65_536
        private val SHUTDOWN = Any()
    }

    private val socket = Socket()
    private val outgoing = LinkedBlockingQueue<Any>()
    override val received = LinkedBlockingQueue<ByteArray>()
    override var connected = false
        private set
    override var refused = false
        private set
    override var ended = false
        private set
    private val threads = ArrayList<Thread>()

    init {
        threads += thread(name = "eab-gear-upstream-write", isDaemon = true) {
            try {
                protect(socket)
                socket.tcpNoDelay = true
                socket.connect(InetSocketAddress(InetAddress.getByAddress(host), port), CONNECT_TIMEOUT)
                threads += thread(name = "eab-gear-upstream-read", isDaemon = true) { read(socket.getInputStream()) }
                connected = true
                val out = socket.getOutputStream()
                while (true) {
                    val item = outgoing.take()
                    if (item === SHUTDOWN) socket.shutdownOutput() else out.write(item as ByteArray)
                }
            } catch (e: Exception) {
                refused = !connected
                close()
            }
        }
    }

    private fun read(input: java.io.InputStream) {
        val buffer = ByteArray(READ_BUFFER)
        try {
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                received.put(buffer.copyOf(count))
            }
        } catch (e: Exception) {
            // the socket's end, by the server or by close()
        } finally {
            close()
        }
    }

    override fun send(data: ByteArray) {
        outgoing.put(data)
    }

    override fun shutdownOutput() {
        outgoing.put(SHUTDOWN)
    }

    /** Idempotent: the engine, a failed write and the reader's end all come here. */
    @Synchronized
    override fun close() {
        ended = true
        runCatching { socket.close() }
    }
}
