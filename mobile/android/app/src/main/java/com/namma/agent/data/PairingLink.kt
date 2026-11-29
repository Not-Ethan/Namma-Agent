package com.namma.agent.data

import com.namma.agent.PairRequest
import java.net.URI
import java.net.URLDecoder

/**
 * Read a pairing QR / link. Two shapes:
 *  - `namma://pair?url=<agent>&code=<code>` (deep link)
 *  - `http(s)://<agent>/pair#code=<code>` (what QRs carry, so any camera app opens
 *    the agent's own pairing page; `?code=` works too)
 * Returns null when the text isn't a pairing link.
 */
fun parsePairingLink(raw: String): PairRequest? {
    val text = raw.trim()
    val uri = runCatching { URI(text) }.getOrNull() ?: return null
    fun params(s: String?): Map<String, String> = s.orEmpty().split('&').mapNotNull { kv ->
        val i = kv.indexOf('='); if (i <= 0) null
        else kv.substring(0, i) to runCatching { URLDecoder.decode(kv.substring(i + 1), "UTF-8") }.getOrDefault(kv.substring(i + 1))
    }.toMap()
    return when (uri.scheme?.lowercase()) {
        "namma" -> {
            if (uri.host != "pair" && !text.startsWith("namma://pair")) return null
            val q = params(uri.rawQuery)
            val code = q["code"].orEmpty()
            if (code.isBlank()) null else PairRequest(q["url"].orEmpty().trimEnd('/'), code)
        }
        "http", "https" -> {
            val path = uri.rawPath.orEmpty().trimEnd('/')
            if (!path.endsWith("/pair")) return null
            val code = params(uri.rawFragment)["code"] ?: params(uri.rawQuery)["code"] ?: return null
            if (code.isBlank()) return null
            val base = "${uri.scheme}://${uri.rawAuthority}${path.removeSuffix("/pair")}"
            PairRequest(base, code)
        }
        else -> null
    }
}
