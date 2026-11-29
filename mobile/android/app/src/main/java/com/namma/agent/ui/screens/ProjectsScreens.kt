package com.namma.agent.ui.screens

import com.namma.agent.ui.components.T
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.PrimaryTabRow
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.namma.agent.data.a
import com.namma.agent.data.friendly
import com.namma.agent.data.i
import com.namma.agent.data.jsonOf
import com.namma.agent.data.o
import com.namma.agent.data.objs
import com.namma.agent.data.parseTime
import com.namma.agent.data.relativeTime
import com.namma.agent.data.s
import com.namma.agent.data.strings
import com.namma.agent.ui.LocalSnackbar
import com.namma.agent.ui.Nav
import com.namma.agent.ui.Refreshable
import com.namma.agent.ui.components.AppTopBar
import com.namma.agent.ui.components.Chip
import com.namma.agent.ui.components.ConfirmDialog
import com.namma.agent.ui.components.EmptyState
import com.namma.agent.ui.components.ErrorState
import com.namma.agent.ui.components.ListRow
import com.namma.agent.ui.components.LoadingState
import com.namma.agent.ui.components.RowGroup
import com.namma.agent.ui.components.ScreenTitle
import com.namma.agent.ui.components.SectionLabel
import com.namma.agent.ui.components.TextInputDialog
import com.namma.agent.ui.components.TouchTarget
import com.namma.agent.ui.rememberActions
import com.namma.agent.ui.rememberLoaded
import com.namma.agent.LocalApp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject

@Composable
fun ProjectsScreen(nav: Nav) {
    val data = rememberLoaded { it.get("/api/projects").objs("projects") }
    val actions = rememberActions()
    var creating by remember { mutableStateOf(false) }

    Box(Modifier.fillMaxSize().statusBarsPadding()) {
        Column {
            ScreenTitle("Projects", "Chats, files and a coding agent per project")
            Refreshable(data) {
                val list = data.value
                when {
                    data.loading && list == null -> LoadingState()
                    data.error != null && list == null -> ErrorState(data.error!!, { data.reload() })
                    list.isNullOrEmpty() -> EmptyState(T.Folder, "No projects yet",
                        "Group chats, documents and notes around one goal. The coding agent can work in a project's folder on your computer or server.") {
                        Button(onClick = { creating = true }, modifier = Modifier.heightIn(min = TouchTarget)) { Text("Create a project") }
                    }
                    else -> LazyColumn(contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 180.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        items(list, key = { it.s("id") }) { p ->
                            Card(
                                onClick = { nav.go("project/${p.s("id")}") },
                                shape = MaterialTheme.shapes.large,
                                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Icon(T.Folder, null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(28.dp))
                                    Spacer(Modifier.width(14.dp))
                                    Column(Modifier.weight(1f)) {
                                        Text(p.s("name"), style = MaterialTheme.typography.titleMedium)
                                        if (p.s("description").isNotBlank()) Text(p.s("description"), style = MaterialTheme.typography.bodyMedium,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                        Spacer(Modifier.size(6.dp))
                                        Text("${p.i("chat_count")} chats · updated ${relativeTime(parseTime(p.s("updated_at")))}",
                                            style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        ExtendedFloatingActionButton(onClick = { creating = true }, icon = { Icon(T.Plus, null) }, text = { Text("New project") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(end = 20.dp, bottom = 108.dp))
    }
    if (creating) ProjectDialog("New project", "", "", onDismiss = { creating = false }) { name, desc ->
        actions.run(after = { data.reload() }) { api ->
            val p = api.post("/api/projects", jsonOf("name" to name, "description" to desc)).o("project")
            if (p.s("id").isNotBlank()) nav.go("project/${p.s("id")}")
        }
    }
}

@Composable
private fun ProjectDialog(title: String, name0: String, desc0: String, onDismiss: () -> Unit, onSave: (String, String) -> Unit) {
    var name by remember { mutableStateOf(name0) }
    var desc by remember { mutableStateOf(desc0) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(name, { name = it }, label = { Text("Name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(desc, { desc = it }, label = { Text("What's it about? (optional)") }, minLines = 2, modifier = Modifier.fillMaxWidth())
            }
        },
        confirmButton = { TextButton(onClick = { onSave(name.trim(), desc.trim()); onDismiss() }, enabled = name.isNotBlank()) { Text("Save") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ProjectScreen(id: String, nav: Nav) {
    val app = LocalApp.current
    val data = rememberLoaded(id) { it.get("/api/projects/$id") }
    val agent = rememberLoaded(id) { runCatching { it.get("/api/projects/$id/agent") }.getOrNull() }
    val actions = rememberActions()
    val snack = LocalSnackbar.current
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var tab by rememberSaveable { mutableStateOf(0) }
    var menu by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf(false) }
    var addingNote by remember { mutableStateOf(false) }
    var uploading by remember { mutableStateOf(false) }

    val project = data.value?.o("project")
    val upload = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        val api = app.link.value?.api
        if (uri == null || api == null) return@rememberLauncherForActivityResult
        uploading = true
        scope.launch {
            try {
                val (name, bytes) = withContext(Dispatchers.IO) {
                    var n = "document"
                    ctx.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c -> if (c.moveToFirst()) n = c.getString(0) ?: n }
                    n to (ctx.contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: ByteArray(0))
                }
                val r = api.upload("/api/projects/$id/documents", name, ctx.contentResolver.getType(uri) ?: "application/octet-stream", bytes)
                snack.showSnackbar(if (r.s("ok") == "true") "Added $name to the project" else r.s("error").ifBlank { "Upload failed" })
                data.reload()
            } catch (e: Exception) {
                snack.showSnackbar(e.friendly())
            } finally { uploading = false }
        }
    }

    Scaffold(
        containerColor = androidx.compose.ui.graphics.Color.Transparent,
        topBar = {
            AppTopBar(project?.s("name") ?: "Project", project?.s("description"), onBack = { nav.back() }) {
                Box {
                    IconButton(onClick = { menu = true }) { Icon(T.DotsVertical, "Project options") }
                    DropdownMenu(menu, { menu = false }) {
                        DropdownMenuItem(text = { Text("Edit details") }, leadingIcon = { Icon(T.Pencil, null) }, onClick = { menu = false; editing = true })
                        DropdownMenuItem(text = { Text("Delete project") }, leadingIcon = { Icon(T.Trash, null) }, onClick = { menu = false; deleting = true })
                    }
                }
            }
        },
        floatingActionButton = {
            when (tab) {
                0 -> ExtendedFloatingActionButton(onClick = {
                    actions.run { api -> api.post("/api/projects/$id/sessions").s("session_id").takeIf { it.isNotBlank() }?.let { nav.chat(it) } }
                }, icon = { Icon(T.Plus, null) }, text = { Text("New chat") })
                1 -> ExtendedFloatingActionButton(onClick = { if (!uploading) upload.launch("*/*") },
                    icon = { Icon(T.FileUpload, null) }, text = { Text(if (uploading) "Uploading…" else "Add document") })
                2 -> ExtendedFloatingActionButton(onClick = { addingNote = true }, icon = { Icon(T.Plus, null) }, text = { Text("Add note") })
                else -> Unit
            }
        },
    ) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            PrimaryTabRow(selectedTabIndex = tab) {
                listOf("Chats", "Files", "Notes", "Agent").forEachIndexed { i, label ->
                    Tab(selected = tab == i, onClick = { tab = i }, text = { Text(label) }, modifier = Modifier.heightIn(min = TouchTarget))
                }
            }
            Refreshable(data) {
                val d = data.value
                when {
                    data.loading && d == null -> LoadingState()
                    data.error != null && d == null -> ErrorState(data.error!!, { data.reload() })
                    d != null -> when (tab) {
                        0 -> SimpleList(d.objs("sessions"), T.Message, "No chats in this project yet",
                            "Project chats remember the project's notes and documents.") { s ->
                            ListRow(s.s("title").ifBlank { "Untitled chat" }, relativeTime(parseTime(s.s("updated_at"))),
                                icon = T.Message, onClick = { nav.chat(s.s("id")) })
                        }
                        1 -> SimpleList(d.objs("documents"), T.FileText, "No documents",
                            "Add PDFs, notes or code — the agent searches them when you ask about the project (up to 25 files, 10 MB each).") { doc ->
                            val flagged = doc.s("status") == "flagged"
                            ListRow(
                                doc.s("name").ifBlank { doc.s("filename") }.ifBlank { "Document" },
                                if (flagged) "Held back: it looked like it contained instructions for the AI" else listOf(doc.s("status"), doc.i("chunk_count", doc.i("chunks")).takeIf { it > 0 }?.let { "$it chunks" }).filterNotNull().filter { it.isNotBlank() }.joinToString(" · "),
                                icon = if (flagged) T.AlertTriangle else T.FileText,
                                iconTint = if (flagged) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary,
                                trailing = {
                                    Row {
                                        if (flagged) TextButton(onClick = { actions.run("Included in search", after = { data.reload() }) { it.post("/api/projects/$id/documents/${doc.s("id")}/trust") } }) { Text("Trust") }
                                        IconButton(onClick = { actions.run("Removed", after = { data.reload() }) { it.delete("/api/projects/$id/documents/${doc.s("id")}") } }) {
                                            Icon(T.Trash, "Remove ${doc.s("name")}")
                                        }
                                    }
                                },
                            )
                        }
                        2 -> SimpleList(d.objs("memory"), T.Notes, "No notes",
                            "Notes are facts the agent always keeps in mind in this project's chats.") { m ->
                            ListRow(m.s("content"), relativeTime(parseTime(m.s("created_at"))), icon = T.Notes, maxSubtitleLines = 1,
                                trailing = { IconButton(onClick = { actions.run(after = { data.reload() }) { it.delete("/api/scope_memory/${m.s("id")}") } }) { Icon(T.Trash, "Delete note") } })
                        }
                        else -> AgentTab(id, agent.value, onSaved = { agent.reload() })
                    }
                }
            }
        }
    }

    if (editing && project != null) ProjectDialog("Edit project", project.s("name"), project.s("description"), onDismiss = { editing = false }) { n, desc ->
        actions.run("Saved", after = { data.reload() }) { it.patch("/api/projects/$id", jsonOf("name" to n, "description" to desc)) }
    }
    if (deleting) ConfirmDialog("Delete this project?", "Its chats, notes and documents are removed from your agent.", "Delete", destructive = true,
        onConfirm = { actions.run("Project deleted", after = { nav.back() }) { it.delete("/api/projects/$id") } }, onDismiss = { deleting = false })
    if (addingNote) TextInputDialog("Add a project note", "Note", multiline = true, confirm = "Add",
        supporting = "e.g. \"We deploy to the staging server on Fridays.\"",
        onConfirm = { t -> actions.run("Note added", after = { data.reload() }) { it.post("/api/projects/$id/memory", jsonOf("content" to t)) } },
        onDismiss = { addingNote = false })
}

@Composable
private fun SimpleList(
    items: List<JsonObject>, emptyIcon: androidx.compose.ui.graphics.vector.ImageVector, emptyTitle: String, emptyBody: String,
    row: @Composable (JsonObject) -> Unit,
) {
    if (items.isEmpty()) { EmptyState(emptyIcon, emptyTitle, emptyBody); return }
    LazyColumn(contentPadding = PaddingValues(top = 8.dp, bottom = 120.dp)) { items(items, key = { it.s("id").ifBlank { it.hashCode().toString() } }) { row(it) } }
}

@Composable
private fun AgentTab(id: String, agent: JsonObject?, onSaved: () -> Unit) {
    val actions = rememberActions()
    var workspace by rememberSaveable(agent) { mutableStateOf(agent?.s("workspace").orEmpty()) }
    val checks = agent?.o("checks")
    var test by rememberSaveable(agent) { mutableStateOf(checks?.s("test").orEmpty()) }
    var lint by rememberSaveable(agent) { mutableStateOf(checks?.s("lint").orEmpty()) }
    LazyColumn(contentPadding = PaddingValues(bottom = 120.dp)) {
        item {
            SectionLabel("Coding agent")
            Text("In a project, Faber builds (reads, edits, runs checks, commits) and Mensor plans. They work inside the folder below on the machine your agent runs on.",
                style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(horizontal = 20.dp))
            Spacer(Modifier.size(12.dp))
            Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(workspace, { workspace = it }, label = { Text("Workspace folder (on the agent's machine)") }, singleLine = true,
                    supportingText = { Text(if (agent?.s("exists") == "true") "Folder found" else "e.g. /home/ubuntu/myapp or D:\\code\\myapp") },
                    modifier = Modifier.fillMaxWidth())
                OutlinedTextField(test, { test = it }, label = { Text("Test command (optional)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(lint, { lint = it }, label = { Text("Lint command (optional)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                FilledTonalButton(onClick = {
                    actions.run("Saved", after = onSaved) { api ->
                        api.post("/api/projects/$id/agent", jsonOf("workspace" to workspace, "checks" to mapOf("test" to test, "lint" to lint)))
                    }
                }, modifier = Modifier.heightIn(min = TouchTarget)) { Text("Save") }
            }
        }
        val stack = agent?.a("stack")?.strings().orEmpty()
        if (stack.isNotEmpty()) item {
            SectionLabel("Detected")
            Row(Modifier.padding(horizontal = 20.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) { stack.take(5).forEach { Chip(it) } }
        }
        val crew = agent?.objs("agents").orEmpty()
        if (crew.isNotEmpty()) {
            item { SectionLabel("Crew") }
            item {
                RowGroup {
                    crew.forEach { a ->
                        ListRow("${a.s("role")} · ${a.s("title")}", a.s("description"), icon = T.Code)
                    }
                }
            }
        }
    }
}
