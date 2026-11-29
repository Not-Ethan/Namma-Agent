package com.namma.agent.ui.screens

import com.namma.agent.ui.components.T
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.SubcomposeAsyncImage
import com.namma.agent.LocalApp
import com.namma.agent.data.a
import com.namma.agent.data.jsonOf
import com.namma.agent.data.o
import com.namma.agent.data.objs
import com.namma.agent.data.s
import com.namma.agent.data.strings
import com.namma.agent.ui.Nav
import com.namma.agent.ui.Refreshable
import com.namma.agent.ui.components.Avatar
import com.namma.agent.ui.components.Chip
import com.namma.agent.ui.components.ConfirmDialog
import com.namma.agent.ui.components.ErrorState
import com.namma.agent.ui.components.LoadingState
import com.namma.agent.ui.components.ScreenTitle
import com.namma.agent.ui.components.SectionLabel
import com.namma.agent.ui.rememberActions
import com.namma.agent.ui.rememberLoaded
import kotlinx.serialization.json.JsonObject

@Composable
fun AgentsScreen(nav: Nav, embedded: Boolean = false) {
    val app = LocalApp.current
    val data = rememberLoaded { api ->
        val p = api.get("/api/personas")
        val rooms = runCatching { api.get("/api/rooms/catalog").objs("agents") }.getOrDefault(emptyList())
        p to rooms
    }
    val actions = rememberActions()
    var creating by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf<JsonObject?>(null) }

    Box(Modifier.fillMaxSize().then(if (embedded) Modifier else Modifier.statusBarsPadding())) {
        Column {
            if (!embedded) ScreenTitle("Agents", "Pick who ${app.assistantName} is, and meet the specialists")
            Refreshable(data) {
                val d = data.value
                when {
                    data.loading && d == null -> LoadingState()
                    data.error != null && d == null -> ErrorState(data.error!!, { data.reload() })
                    d != null -> {
                        val (p, rooms) = d
                        val active = p.s("active")
                        LazyColumn(contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 180.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            item { SectionLabel("Personality", Modifier.padding(start = 4.dp)) }
                            items(p.objs("personas"), key = { it.s("id") }) { persona ->
                                PersonaCard(persona, persona.s("id") == active,
                                    onActivate = { actions.run("${persona.s("name")} is now active", after = { data.reload(); app.refreshConfig() }) { api -> api.post("/api/persona", jsonOf("id" to persona.s("id"))) } },
                                    onDelete = if (persona.s("source") == "user") ({ deleting = persona }) else null)
                            }
                            if (rooms.isNotEmpty()) {
                                item { SectionLabel("Specialists", Modifier.padding(start = 4.dp)) }
                                item {
                                    Text("These run the Learning Room and Projects. They take over automatically when you open a lesson or a project chat.",
                                        style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(horizontal = 4.dp))
                                }
                                items(rooms, key = { "room-" + it.s("id") }) { RoomAgentCard(it) }
                            }
                        }
                    }
                }
            }
        }
        ExtendedFloatingActionButton(onClick = { creating = true }, icon = { Icon(T.Plus, null) }, text = { Text("Create agent") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(end = 20.dp, bottom = if (embedded) 24.dp else 108.dp))
    }
    if (creating) CreatePersonaDialog(onDismiss = { creating = false }, onSaved = { data.reload() })
    deleting?.let { p ->
        ConfirmDialog("Delete ${p.s("name")}?", "This personality is removed. Your chats and memory stay.", "Delete", destructive = true,
            onConfirm = { actions.run("Deleted", after = { data.reload() }) { it.delete("/api/personas/${p.s("id")}") } }, onDismiss = { deleting = null })
    }
}

@Composable
private fun PersonaCard(p: JsonObject, active: Boolean, onActivate: () -> Unit, onDelete: (() -> Unit)?) {
    val app = LocalApp.current
    val portrait = p.s("portrait")
    Card(
        onClick = onActivate,
        shape = MaterialTheme.shapes.large,
        colors = CardDefaults.cardColors(containerColor = if (active) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceContainerLow),
        border = if (active) BorderStroke(2.dp, MaterialTheme.colorScheme.primary) else null,
        modifier = Modifier.fillMaxWidth().semantics { stateDescription = if (active) "Active" else "Not active" },
    ) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            com.namma.agent.ui.components.PersonaCoin(p.s("id"), p.s("name"), 56.dp, portrait = portrait)
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(p.s("name"), style = MaterialTheme.typography.titleMedium)
                    if (p.s("title").isNotBlank()) { Spacer(Modifier.width(8.dp)); Chip(p.s("title")) }
                }
                if (p.s("tone").isNotBlank()) Text(p.s("tone"), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (p.s("best_for").isNotBlank()) Text("Best for ${p.s("best_for")}", style = MaterialTheme.typography.bodyMedium, maxLines = 3, overflow = TextOverflow.Ellipsis)
            }
            if (active) Icon(T.CircleCheck, "Active", tint = MaterialTheme.colorScheme.primary)
            else if (onDelete != null) IconButton(onClick = onDelete) { Icon(T.Trash, "Delete ${p.s("name")}") }
        }
    }
}

@Composable
private fun RoomAgentCard(a: JsonObject) {
    Card(shape = MaterialTheme.shapes.large, colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.Top) {
            Icon(if (a.s("room") == "learning") T.School else T.Sparkles, null,
                tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(28.dp).padding(top = 2.dp))
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text("${a.s("role")} · ${a.s("title")}", style = MaterialTheme.typography.titleSmall)
                Text(a.s("description"), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                val tools = a.objs("tools").count { it.s("available") != "false" }
                Text("${if (a.s("room") == "learning") "Learning Room" else "Projects"} · $tools tools", style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(top = 4.dp))
            }
        }
    }
}

@Composable
private fun CreatePersonaDialog(onDismiss: () -> Unit, onSaved: () -> Unit) {
    val actions = rememberActions()
    var description by remember { mutableStateOf("") }
    var draft by remember { mutableStateOf<JsonObject?>(null) }
    var busy by remember { mutableStateOf(false) }
    var name by remember { mutableStateOf("") }
    var identity by remember { mutableStateOf("") }
    var tone by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text(if (draft == null) "Create an agent" else "Review the draft") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                if (draft == null) {
                    Text("Describe the personality you want. Your agent drafts it; you review before saving.", style = MaterialTheme.typography.bodyMedium)
                    OutlinedTextField(description, { description = it }, label = { Text("e.g. a blunt fitness coach who keeps me accountable") },
                        minLines = 3, modifier = Modifier.fillMaxWidth())
                    if (busy) Row(verticalAlignment = Alignment.CenterVertically) { CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp); Spacer(Modifier.width(8.dp)); Text("Drafting…") }
                } else {
                    OutlinedTextField(name, { name = it }, label = { Text("Name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                    OutlinedTextField(identity, { identity = it }, label = { Text("Who it is") }, minLines = 2, modifier = Modifier.fillMaxWidth())
                    OutlinedTextField(tone, { tone = it }, label = { Text("Tone") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                    val dos = draft!!.a("dos").strings()
                    if (dos.isNotEmpty()) Text("Does: " + dos.take(4).joinToString("; "), style = MaterialTheme.typography.bodySmall)
                }
            }
        },
        confirmButton = {
            if (draft == null) TextButton(enabled = description.isNotBlank() && !busy, modifier = Modifier.heightIn(min = 48.dp), onClick = {
                busy = true
                actions.run { api ->
                    val r = try { api.post("/api/personas/generate", jsonOf("description" to description)) } finally { busy = false }
                    val p = r.o("persona")
                    if (p.isEmpty()) throw IllegalStateException(r.s("error").ifBlank { "Couldn't draft that — try rephrasing." })
                    draft = p; name = p.s("name"); identity = p.s("identity"); tone = p.s("tone")
                }
            }) { Text("Draft it") }
            else TextButton(enabled = name.isNotBlank(), modifier = Modifier.heightIn(min = 48.dp), onClick = {
                val d = draft!!
                actions.run("${name} saved", after = { onSaved(); onDismiss() }) { api ->
                    val r = api.post("/api/personas", jsonOf("name" to name, "identity" to identity, "tone" to tone,
                        "dos" to d.a("dos"), "donts" to d.a("donts")))
                    if (r.s("ok") == "false") throw IllegalStateException(r.s("error"))
                }
            }) { Text("Save") }
        },
        dismissButton = { TextButton(onClick = onDismiss, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) { Text("Cancel") } },
    )
}
