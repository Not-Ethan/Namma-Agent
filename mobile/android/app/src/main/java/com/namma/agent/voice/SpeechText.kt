package com.namma.agent.voice

import com.namma.agent.ui.components.simpleTex

/** One utterance: a sentence or two, and the language its script says it is in (null = the default voice). */
data class SpeechPart(val text: String, val lang: String? = null)

/**
 * A Markdown reply → what a person would read out. Read-aloud used to say
 * "check mark button", spell out URLs, read TeX source, read every Markdown
 * table cell or skip tables entirely, and mispronounce Kannada or Hindi with the
 * English voice. This keeps the meaning and drops the punctuation noise:
 *
 * - code, diagrams and data blocks become one short note ("there's a code snippet on screen");
 * - question cards say there's a question; reply chips and secure fields are skipped;
 * - small tables are read row by row ("Year 2011: population 920,550"); big ones are summarised;
 * - headings and list items become their own sentences, with a pause;
 * - links read their text; bare URLs read their site ("a link to example.com");
 * - simple maths is spoken (x², a/b, ≤), bigger formulas are noted;
 * - emoji and decorative symbols go; →, ≈, ×, e.g., i.e., vs. are said in words;
 * - each part is tagged with its script's language (Kannada, Hindi, Tamil, …) so
 *   the right voice reads it.
 */
object SpeechText {

    fun prepare(markdown: String): List<SpeechPart> {
        val sentences = mutableListOf<String>()
        blocks(markdown).forEach { sentences += blockToSpeech(it) }
        return chunk(sentences.map { tidy(it) }.filter { it.any(Char::isLetterOrDigit) })
    }

    /** Plain text, for tests and the share/copy paths. */
    fun plain(markdown: String): String = prepare(markdown).joinToString(" ") { it.text }

    // ── blocks ───────────────────────────────────────────────────────────────

    private sealed class Block {
        data class Fence(val lang: String, val body: String) : Block()
        data class Table(val rows: List<List<String>>) : Block()
        data class Lines(val lines: List<String>) : Block()
    }

    private fun blocks(md: String): List<Block> {
        val out = mutableListOf<Block>()
        val lines = md.replace("\r\n", "\n").lines()
        var i = 0
        val para = mutableListOf<String>()
        fun flush() { if (para.isNotEmpty()) { out += Block.Lines(para.toList()); para.clear() } }
        while (i < lines.size) {
            val line = lines[i]
            val fence = Regex("^\\s*(```|~~~)\\s*([\\w-]*)").find(line)
            when {
                fence != null -> {
                    flush()
                    val mark = fence.groupValues[1]
                    val body = StringBuilder()
                    i++
                    while (i < lines.size && !lines[i].trimStart().startsWith(mark)) { body.appendLine(lines[i]); i++ }
                    out += Block.Fence(fence.groupValues[2].lowercase(), body.toString())
                }
                line.trimStart().startsWith("|") -> {
                    flush()
                    val rows = mutableListOf<List<String>>()
                    while (i < lines.size && lines[i].trimStart().startsWith("|")) {
                        val cells = lines[i].trim().trim('|').split('|').map { it.trim() }
                        if (!cells.all { it.matches(Regex(":?-{2,}:?")) || it.isEmpty() }) rows += cells
                        i++
                    }
                    out += Block.Table(rows)
                    continue
                }
                line.isBlank() -> flush()
                else -> para += line
            }
            i++
        }
        flush()
        return out
    }

    private fun blockToSpeech(b: Block): List<String> = when (b) {
        is Block.Fence -> when (b.lang) {
            "question" -> listOf("There's a question for you on screen.")
            "replies", "secret", "json", "data" -> emptyList()
            "mermaid" -> listOf("I drew a diagram on screen.")
            "math", "latex", "tex" -> listOf(simpleTex(b.body.trim())?.let { speakMaths(it) } ?: "There's an equation on screen.")
            else -> listOf("There's a code snippet on screen.")
        }
        is Block.Table -> table(b.rows)
        is Block.Lines -> b.lines.flatMap { line ->
            val t = line.trim()
            when {
                Regex("^#{1,6}\\s+").containsMatchIn(t) -> listOf(endSentence(inline(t.replace(Regex("^#{1,6}\\s+"), ""))))
                Regex("^([-*+]|\\d+[.)])\\s+").containsMatchIn(t) -> listOf(endSentence(inline(t.replace(Regex("^([-*+]|\\d+[.)])\\s+(\\[[ xX]]\\s+)?"), ""))))
                t.startsWith(">") -> listOf(inline(t.trimStart('>', ' ')))
                Regex("^(-{3,}|\\*{3,}|_{3,})$").matches(t) -> emptyList()
                else -> listOf(inline(t))
            }
        }.let { joinParagraph(it) }
    }

    /** Lines of one paragraph join into flowing text; list items and headings stay sentences. */
    private fun joinParagraph(parts: List<String>): List<String> = parts.filter { it.isNotBlank() }

    private fun table(rows: List<List<String>>): List<String> {
        if (rows.isEmpty()) return emptyList()
        val header = rows.first().map { inline(it) }
        val body = rows.drop(1)
        if (body.isEmpty()) return listOf(endSentence(header.joinToString(", ")))
        if (body.size > 6 || header.size > 5) {
            return listOf("There's a table on screen with ${body.size} rows: ${header.filter { it.isNotBlank() }.joinToString(", ")}.")
        }
        return body.map { cells ->
            val c = cells.map { inline(it) }
            val first = c.firstOrNull().orEmpty()
            val rest = c.drop(1).mapIndexedNotNull { j, v ->
                if (v.isBlank()) null else header.getOrNull(j + 1)?.takeIf { it.isNotBlank() }?.let { "$it $v" } ?: v
            }
            endSentence(if (rest.isEmpty()) first else "$first: ${rest.joinToString(", ")}")
        }
    }

    // ── inline text ──────────────────────────────────────────────────────────

    private val URL = Regex("""https?://([^\s/)>\]]+)[^\s)>\]]*""")

    private fun inline(s: String): String {
        var t = s
        t = t.replace(Regex("!\\[[^\\]]*]\\([^)]*\\)"), "")                                  // images
        t = t.replace(Regex("\\[([^\\]]+)]\\(([^)]*)\\)"), "$1")                              // links → their text
        t = URL.replace(t) { m -> "a link to " + m.groupValues[1].removePrefix("www.") }       // bare URLs → the site
        t = Regex("\\$\\$([^$]+)\\$\\$|\\$([^$\\n]+?)\\$|\\\\\\((.+?)\\\\\\)").replace(t) { m ->  // maths
            val tex = m.groupValues.drop(1).firstOrNull { it.isNotEmpty() }.orEmpty()
            simpleTex(tex)?.let { speakMaths(it) } ?: "a formula"
        }
        t = t.replace(Regex("`([^`]+)`"), "$1")
        t = t.replace(Regex("(\\*\\*|__|\\*|_|~~)(?=\\S)(.+?)(?<=\\S)\\1"), "$2")
        return t
    }

    /** Words for symbols, and no emoji or decoration. */
    private fun tidy(s: String): String {
        var t = s
        for ((from, to) in WORDS) t = t.replace(from, to)
        t = t.replace(Regex("(?<=\\d)\\s*[x×]\\s*(?=\\d)"), " times ")
        // Number ranges ("2023–2024", "3-5") read as "to"; phone numbers and long codes don't.
        t = t.replace(Regex("(?<![\\d-])(\\d{1,4})\\s*[–-]\\s*(\\d{1,4})(?![\\d-])"), "$1 to $2")
        t = t.replace("–", ", ")
        t = t.replace(Regex("[\\p{So}\\p{Cn}\\uFE0F\\u200D\\u20E3]"), "")                    // emoji, symbols, joiners
        t = t.replace(Regex("[*_#>|~^`\\\\]"), " ")
        t = t.replace(Regex("\\s+([,.;:!?])"), "$1").replace(Regex("\\s+"), " ").trim()
        return t
    }

    private fun speakMaths(u: String): String {
        var t = u
        for ((from, to) in MATHS) t = t.replace(from, to)
        return t
    }

    private fun endSentence(s: String): String {
        val t = s.trim()
        return if (t.isEmpty() || t.last() in ".!?:;…") t else "$t."
    }

    private val WORDS = listOf(
        "→" to " to ", "⇒" to " so ", "←" to " from ", "↔" to " and ", "≈" to " about ", "~" to " about ",
        "≤" to " at most ", "≥" to " at least ", "≠" to " is not ", "±" to " plus or minus ", "&" to " and ",
        "e.g." to "for example", "E.g." to "For example", "i.e." to "that is", "etc." to "et cetera", " vs. " to " versus ",
        " vs " to " versus ", "w/ " to "with ", "°C" to " degrees Celsius", "°F" to " degrees Fahrenheit", "•" to ",",
        "—" to ", ", "…" to "...", "°" to " degrees",
    )

    private val MATHS = listOf(
        "²" to " squared", "³" to " cubed", "√" to "the square root of ", "−" to " minus ", "×" to " times ", "÷" to " divided by ",
        "/" to " over ", "=" to " equals ", "π" to "pi", "∞" to "infinity", "Σ" to "the sum of", "Δ" to "delta",
    )

    // ── chunking + language ─────────────────────────────────────────────────

    /** Sentences → utterances of ≤ [MAX] characters that never mix scripts. */
    private fun chunk(parts: List<String>): List<SpeechPart> {
        val sentences = parts.flatMap { splitSentences(it) }
        val out = mutableListOf<SpeechPart>()
        for (s in sentences) {
            val lang = scriptLanguage(s)
            val last = out.lastOrNull()
            if (last != null && last.lang == lang && last.text.length + s.length + 1 <= MAX) out[out.lastIndex] = last.copy(text = last.text + " " + s)
            else out += SpeechPart(s.take(3900), lang)
        }
        return out
    }

    private const val MAX = 320

    /** Split at sentence ends, but not after "Dr." "No." or inside "3.5". */
    fun splitSentences(t: String): List<String> {
        val out = mutableListOf<String>()
        var start = 0
        val m = Regex("([.!?।]+)(\\s+)").findAll(t)
        for (hit in m) {
            val end = hit.range.first + hit.groupValues[1].length
            val word = t.substring(start, end).trimEnd('.', '!', '?').substringAfterLast(' ')
            if (word in ABBREV) continue
            out += t.substring(start, end).trim()
            start = hit.range.last + 1
        }
        if (start < t.length) out += t.substring(start).trim()
        return out.filter { it.isNotBlank() }
    }

    private val ABBREV = setOf("Dr", "Mr", "Mrs", "Ms", "St", "No", "vs", "approx", "Prof", "Jr", "Sr", "Fig", "Rs")

    /**
     * The language a run of text is written in, from its letters: Kannada, Hindi /
     * Marathi (Devanagari), Tamil, Telugu, Malayalam, Bengali, Gujarati, Punjabi,
     * Arabic, … Latin-script text returns null (the default voice).
     */
    fun scriptLanguage(t: String): String? {
        val counts = HashMap<String, Int>()
        var latin = 0
        for (ch in t) {
            if (!ch.isLetter()) continue
            val code = ch.code
            val lang = SCRIPTS.firstOrNull { (range, _) -> code in range }?.second
            if (lang == null) { if (code < 0x0250) latin++ } else counts[lang] = (counts[lang] ?: 0) + 1
        }
        val best = counts.maxByOrNull { it.value } ?: return null
        return if (best.value >= latin) best.key else null
    }

    private val SCRIPTS: List<Pair<IntRange, String>> = listOf(
        0x0C80..0x0CFF to "kn", 0x0900..0x097F to "hi", 0x0B80..0x0BFF to "ta", 0x0C00..0x0C7F to "te",
        0x0D00..0x0D7F to "ml", 0x0980..0x09FF to "bn", 0x0A80..0x0AFF to "gu", 0x0A00..0x0A7F to "pa",
        0x0B00..0x0B7F to "or", 0x0600..0x06FF to "ar", 0x0590..0x05FF to "he", 0x0400..0x04FF to "ru",
        0x0370..0x03FF to "el", 0x0E00..0x0E7F to "th", 0x3040..0x30FF to "ja", 0xAC00..0xD7AF to "ko",
        0x4E00..0x9FFF to "zh",
    )
}

/**
 * Read a reply while it streams: hands over finished blocks (and finished
 * sentences of the paragraph being written) exactly once, so speech starts with
 * the first sentence instead of after the whole answer.
 */
class StreamCutter {
    private var spoken = ""          // the raw reply text already handed over

    /** New parts to speak, given the reply so far; [done] = the reply is complete. */
    fun feed(text: String, done: Boolean): List<SpeechPart> {
        // The final text can differ from the stream (a progress note removed): carry on after
        // what was already read if it is still there, else stop rather than read it twice.
        val from = when {
            text.startsWith(spoken) -> spoken.length
            else -> {
                val tail = spoken.takeLast(40)
                val at = if (tail.isNotEmpty()) text.indexOf(tail) else -1
                if (at < 0) { spoken = text; return emptyList() }
                at + tail.length
            }
        }
        if (from >= text.length) return emptyList()
        val rest = text.substring(from)
        val cut = if (done) rest.length else safeCut(rest)
        if (cut <= 0) return emptyList()
        spoken = text.substring(0, from + cut)
        return SpeechText.prepare(rest.substring(0, cut))
    }

    /** Up to the last finished block, or the last finished sentence of a plain paragraph. */
    private fun safeCut(rest: String): Int {
        val fences = Regex("(?m)^[ \\t]*(```|~~~)").findAll(rest).toList()
        val open = fences.size % 2 == 1
        val limit = if (open) fences.last().range.first else rest.length
        val blockEnd = (rest.lastIndexOf("\n\n", (limit - 2).coerceAtLeast(0)).takeIf { it >= 0 }?.let { it + 2 } ?: 0)
            .coerceAtMost(limit)
        val tail = rest.substring(blockEnd, limit)
        val plainParagraph = tail.isNotBlank() && !Regex("^\\s*([|>#]|[-*+]\\s|\\d+[.)]\\s|```|~~~)").containsMatchIn(tail)
        if (!open && plainParagraph) {
            val sentenceEnd = Regex("[.!?।](\\s+)").findAll(tail).lastOrNull()
            if (sentenceEnd != null) return blockEnd + sentenceEnd.range.last + 1
        }
        return blockEnd
    }
}
