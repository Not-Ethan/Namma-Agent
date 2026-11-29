package com.namma.agent.data

import com.namma.agent.ui.chat.Msg
import com.namma.agent.ui.chat.Todo

// The chat's working context for the phone's workspace sheet — the same data the
// desktop's side pane shows (webui promptGroups.js + chatFiles.js): sub-agent
// runs, plans and files, grouped by the prompt that produced them, newest first.

/** A file the chat touched: something attached, or something the agent made. */
data class ChatFile(
    val key: String, val name: String, val url: String?, val path: String?,
    val kind: String, val source: String, val messageId: String,
)

private val MEDIA_URL = Regex("""/api/media/[^)\s"'<>]+""")
private val ATTACHED = Regex("""I attached (?:a file|an image) saved (?:in your workspace )?at (\S+) \(([^)]+)\)""")

private val KINDS = listOf(
    "image" to Regex("""\.(png|jpe?g|gif|webp|svg|avif|bmp)$""", RegexOption.IGNORE_CASE),
    "html" to Regex("""\.html?$""", RegexOption.IGNORE_CASE),
    "pdf" to Regex("""\.pdf$""", RegexOption.IGNORE_CASE),
    "audio" to Regex("""\.(mp3|wav|ogg|m4a|flac)$""", RegexOption.IGNORE_CASE),
    "video" to Regex("""\.(mp4|webm|mov)$""", RegexOption.IGNORE_CASE),
    "text" to Regex("""\.(txt|md|csv|json|ya?ml|py|js|ts|jsx|tsx|css|log|xml|toml|ini|sh|kt)$""", RegexOption.IGNORE_CASE),
)

fun fileKind(name: String): String {
    val clean = name.substringBefore('?').substringBefore('#')
    return KINDS.firstOrNull { (_, re) -> re.containsMatchIn(clean) }?.first ?: "other"
}

private fun baseName(p: String) = runCatching { java.net.URLDecoder.decode(p.substringBefore('?').substringBefore('#').substringAfterLast('/').substringAfterLast('\\'), "UTF-8") }
    .getOrDefault(p)

/** Every file a chat touched, in order (chatFiles.js collectChatFiles). */
fun collectChatFiles(messages: List<Msg>): List<ChatFile> {
    val seen = LinkedHashMap<String, ChatFile>()
    for (m in messages) {
        if (m.role == "user") ATTACHED.findAll(m.text).forEach { hit ->
            val path = hit.groupValues[1]; val name = hit.groupValues[2]
            seen.getOrPut("att:$path") { ChatFile("att:$path", name, null, path, fileKind(name), "attachment", m.id) }
        }
        MEDIA_URL.findAll(m.text).forEach { hit ->
            val clean = hit.value.trimEnd('.', ',', ';', ':', '!')
            val key = "media:" + clean.substringBefore('?').substringBefore('#')
            seen.getOrPut(key) { ChatFile(key, baseName(clean), clean, null, fileKind(clean), "generated", m.id) }
        }
    }
    return seen.values.toList()
}

/** One prompt and what it produced (promptGroups.js). */
data class PromptGroup(
    val key: String, val messageId: String?, val text: String,
    val runs: List<SubRun>, val plan: List<Todo>, val files: List<ChatFile>,
)

/**
 * One group per prompt, newest first, with its runs, plan and files. Runs match by the
 * prompt's saved id; runs whose prompt isn't in view collect under "Earlier runs".
 */
fun promptGroups(messages: List<Msg>, runs: List<SubRun>, todos: List<Todo>, todosFor: String?, files: List<ChatFile>): List<PromptGroup> {
    data class G(val key: String, val messageId: String, val dbId: String?, val text: String, val msgs: MutableList<Msg>)
    val groups = mutableListOf<G>()
    for (m in messages) {
        if (m.role == "user") groups += G(m.dbId ?: m.id, m.id, m.dbId, m.text.trim(), mutableListOf(m))
        else groups.lastOrNull()?.msgs?.add(m)
    }
    val byDb = groups.filter { it.dbId != null }.associateBy { it.dbId!! }
    val runsOf = HashMap<String, MutableList<SubRun>>()
    val orphans = mutableListOf<SubRun>()
    for (r in runs) {
        val g = r.promptTurnId?.let { byDb[it] }
        if (g != null) runsOf.getOrPut(g.key) { mutableListOf() } += r else orphans += r
    }
    val owner = HashMap<String, String>()
    for (g in groups) for (m in g.msgs) owner[m.id] = g.key
    val filesOf = files.groupBy { owner[it.messageId] }
    val out = groups.map { g ->
        val plan = if (todosFor != null && todosFor == g.key && todos.isNotEmpty()) todos
        else g.msgs.lastOrNull { it.plan.isNotEmpty() }?.plan.orEmpty()
        PromptGroup(g.key, g.messageId, g.text, runsOf[g.key].orEmpty(), plan, filesOf[g.key].orEmpty())
    }.reversed().toMutableList()
    if (orphans.isNotEmpty()) out += PromptGroup("earlier", null, "Earlier runs", orphans, emptyList(), emptyList())
    return out
}

/** The composer dock shows only the current prompt's runs (plus anything still running). */
fun currentPromptRuns(runs: List<SubRun>, messages: List<Msg>): List<SubRun> {
    val last = messages.lastOrNull { it.role == "user" } ?: return emptyList()
    return runs.filter { r -> if (r.promptTurnId != null) last.dbId != null && r.promptTurnId == last.dbId else r.active }
}

/** What the agent's prompt text looks like in a group header ("[build path] …" shown plainly). */
fun promptLabel(text: String): String = text.removePrefix("[build path]").removePrefix("[setup]").trim()
    .replace(Regex("""I attached (?:a file|an image) saved (?:in your workspace )?at \S+ \(([^)]+)\)\.?"""), "📎 $1")
    .lineSequence().firstOrNull { it.isNotBlank() }.orEmpty().take(120)
