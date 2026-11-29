package com.namma.agent.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException

/** An agent that answered on this network (core/lan.py's UDP responder). */
data class FoundAgent(val name: String, val url: String, val version: String)

/**
 * "Find agents on this Wi-Fi": broadcast NAMMA_DISCOVER on UDP 48765 and
 * collect the answers for [timeoutMs]. Works when the agent has phone access
 * on (desktop: Settings → Devices) or runs with `namma serve --lan`.
 */
suspend fun discoverAgents(timeoutMs: Int = 1600): List<FoundAgent> = withContext(Dispatchers.IO) {
    val found = linkedMapOf<String, FoundAgent>()
    runCatching {
        DatagramSocket().use { sock ->
            sock.broadcast = true
            sock.soTimeout = 300
            val msg = "NAMMA_DISCOVER".toByteArray()
            val targets = (broadcastAddresses() + InetAddress.getByName("255.255.255.255")).distinct()
            targets.forEach { addr -> runCatching { sock.send(DatagramPacket(msg, msg.size, addr, 48765)) } }
            val until = System.currentTimeMillis() + timeoutMs
            val buf = ByteArray(1024)
            while (System.currentTimeMillis() < until) {
                val pkt = DatagramPacket(buf, buf.size)
                try {
                    sock.receive(pkt)
                } catch (_: SocketTimeoutException) {
                    continue
                }
                val o = runCatching { JsonCodec.parseToJsonElement(String(pkt.data, 0, pkt.length)).obj() }.getOrNull() ?: continue
                if (o.s("product") != "namma-agent") continue
                // The agent names the address it sees us on; if that's loopback (emulator NAT,
                // or a reply routed oddly), the packet's own source address is the right one.
                val from = pkt.address.hostAddress.orEmpty()
                val stated = o.s("url")
                val port = Regex(":(\\d+)\$").find(stated)?.groupValues?.get(1) ?: "8765"
                val url = if (stated.isBlank() || stated.contains("://127.") || stated.contains("://localhost")) "http://$from:$port" else stated
                found[url] = FoundAgent(o.s("name").ifBlank { "Namma Agent" }, url, o.s("version"))
            }
        }
    }
    found.values.toList()
}

private fun broadcastAddresses(): List<InetAddress> = runCatching {
    NetworkInterface.getNetworkInterfaces().toList()
        .filter { it.isUp && !it.isLoopback }
        .flatMap { it.interfaceAddresses.mapNotNull { a -> a.broadcast } }
}.getOrDefault(emptyList())
