package com.namma.agent.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.namma.agent.LocalApp
import com.namma.agent.data.b
import com.namma.agent.data.d
import com.namma.agent.data.i
import com.namma.agent.data.jsonOf
import com.namma.agent.data.o
import com.namma.agent.data.objs
import com.namma.agent.data.parseTime
import com.namma.agent.data.relativeTime
import com.namma.agent.data.s
import com.namma.agent.ui.Nav
import com.namma.agent.ui.components.ListRow
import com.namma.agent.ui.components.SectionLabel
import com.namma.agent.ui.components.T
import com.namma.agent.ui.components.TextInputDialog
import com.namma.agent.ui.rememberActions
import com.namma.agent.ui.rememberLoaded
import com.namma.agent.ui.theme.NammaTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

// The desktop Memory page on a phone: the knowledge graph you can pan, zoom and
// tap (MemoryGraph.jsx), ranked entities (RankedView.jsx), core memory, and
// search. Entity colours are the desktop's chart tokens (graphModel.js).

private val TYPE_ORDER = listOf("person", "organization", "place", "event", "project", "technology", "animal", "product", "concept")
private val LIGHT = listOf(Color(37, 99, 235), Color(217, 119, 6), Color(5, 150, 105), Color(220, 38, 38),
    Color(124, 58, 237), Color(8, 145, 178), Color(219, 39, 119), Color(101, 163, 13))
private val DARK = listOf(Color(96, 165, 250), Color(251, 191, 36), Color(52, 211, 153), Color(248, 113, 113),
    Color(167, 139, 250), Color(34, 211, 238), Color(244, 114, 182), Color(163, 230, 53))

@Composable
private fun typeColor(type: String): Color {
    val t = NammaTheme.tokens
    val ty = type.ifBlank { "concept" }.lowercase()
    if (ty == "concept") return t.fgSubtle
    val idx = TYPE_ORDER.indexOf(ty).takeIf { it in 0..7 } ?: (abs(ty.fold(0) { h, c -> h * 31 + c.code }) % 8)
    return (if (t.dark) DARK else LIGHT)[idx]
}

private data class GNode(val id: String, val label: String, val type: String, val self: Boolean, val score: Double, val degree: Int)
private data class GEdge(val source: String, val target: String, val rel: String, val expired: Boolean)

private fun parseGraph(g: JsonObject): Pair<List<GNode>, List<GEdge>> {
    val nodes = g.objs("nodes").map {
        GNode(it.s("id"), it.s("label").ifBlank { it.s("name") }, it.s("type").ifBlank { "concept" }, it.b("is_self"), it.d("score") ?: 0.0, it.i("degree"))
    }
    val ids = nodes.map { it.id }.toSet()
    val edges = g.objs("edges").mapNotNull {
        val e = GEdge(it.s("source"), it.s("target"), it.s("relation").ifBlank { it.s("rel").replace('_', ' ') }, it.b("expired"))
        if (e.source in ids && e.target in ids && !e.expired) e else null
    }
    return nodes to edges
}

/** Fruchterman–Reingold with gravity, seeded by id so a graph always lays out the same way. */
private fun layout(nodes: List<GNode>, edges: List<GEdge>): Map<String, Offset> {
    val n = nodes.size
    if (n == 0) return emptyMap()
    val idx = nodes.withIndex().associate { it.value.id to it.index }
    val x = DoubleArray(n); val y = DoubleArray(n)
    val side = 600.0 * sqrt(max(1.0, n / 25.0))
    nodes.forEachIndexed { i, nd ->
        val h = nd.id.hashCode()
        val a = (h and 0xffff) / 65535.0 * 2 * Math.PI
        val r = if (nd.self) 0.0 else side * (0.15 + 0.35 * (((h ushr 16) and 0xffff) / 65535.0))
        x[i] = r * cos(a); y[i] = r * sin(a)
    }
    val k = sqrt(side * side / n) * 0.55
    val e = edges.mapNotNull { ed -> val a = idx[ed.source]; val b = idx[ed.target]; if (a != null && b != null && a != b) a to b else null }
    val dx = DoubleArray(n); val dy = DoubleArray(n)
    var temp = side / 8
    val iters = if (n > 250) 180 else 260
    repeat(iters) {
        java.util.Arrays.fill(dx, 0.0); java.util.Arrays.fill(dy, 0.0)
        for (i in 0 until n) for (j in i + 1 until n) {
            var ddx = x[i] - x[j]; var ddy = y[i] - y[j]
            var d2 = ddx * ddx + ddy * ddy
            if (d2 < 0.01) { ddx = 0.1 * (i - j); ddy = 0.1; d2 = ddx * ddx + ddy * ddy }
            val f = k * k / d2
            dx[i] += ddx * f; dy[i] += ddy * f; dx[j] -= ddx * f; dy[j] -= ddy * f
        }
        for ((a, b) in e) {
            val ddx = x[a] - x[b]; val ddy = y[a] - y[b]
            val d = sqrt(ddx * ddx + ddy * ddy).coerceAtLeast(0.01)
            val f = d / k
            dx[a] -= ddx * f; dy[a] -= ddy * f; dx[b] += ddx * f; dy[b] += ddy * f
        }
        for (i in 0 until n) {
            dx[i] -= x[i] * 0.02; dy[i] -= y[i] * 0.02            // gravity keeps islands close
            val d = sqrt(dx[i] * dx[i] + dy[i] * dy[i]).coerceAtLeast(0.01)
            val step = min(d, temp)
            x[i] += dx[i] / d * step; y[i] += dy[i] / d * step
        }
        temp *= 0.985
    }
    return nodes.withIndex().associate { (i, nd) -> nd.id to Offset(x[i].toFloat(), y[i].toFloat()) }
}

@Composable
fun MemoryScreen(nav: Nav, asTab: Boolean = false) {
    var tab by rememberSaveable { mutableStateOf("graph") }
    var entity by remember { mutableStateOf<String?>(null) }
    val status = rememberLoaded { it.get("/api/memory/status") }
    SubScreen("Memory", nav, subtitle = "What your agent knows about you", showBack = !asTab,
        actions = { IconButton(onClick = { status.reload() }) { Icon(T.Refresh, "Refresh") } }) {
        Column(Modifier.fillMaxSize()) {
            val st = status.value
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MiniStat("Facts", st?.i("items"), Modifier.weight(1f))
                MiniStat("Entities", st?.i("entities"), Modifier.weight(1f))
                MiniStat("Links", st?.i("relations"), Modifier.weight(1f))
            }
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("graph" to "Graph", "ranked" to "Entities", "core" to "Core memory", "search" to "Search").forEach { (id, label) ->
                    Pill(label, tab == id) { tab = id }
                }
            }
            Box(Modifier.weight(1f).fillMaxWidth()) {
                when (tab) {
                    "graph" -> GraphView(onOpen = { entity = it })
                    "ranked" -> RankedView(onOpen = { entity = it })
                    "core" -> CoreView()
                    else -> SearchView(onOpen = { entity = it })
                }
            }
        }
    }
    entity?.let { id -> EntitySheet(id, onClose = { entity = null }, onOpen = { entity = it }) }
}

@Composable
private fun MiniStat(label: String, value: Int?, modifier: Modifier) {
    val t = NammaTheme.tokens
    Surface(color = t.surface.copy(alpha = 0.92f), shape = RoundedCornerShape(12.dp), border = BorderStroke(1.dp, t.border),
        modifier = modifier.semantics(mergeDescendants = true) {}) {
        Column(Modifier.padding(horizontal = 12.dp, vertical = 8.dp)) {
            Text(value?.toString() ?: "–", style = MaterialTheme.typography.titleLarge)
            Text(label, style = MaterialTheme.typography.labelSmall, color = t.fgMuted)
        }
    }
}

@Composable
private fun Pill(label: String, on: Boolean, dot: Color? = null, onClick: () -> Unit) {
    val t = NammaTheme.tokens
    Surface(onClick = onClick, shape = RoundedCornerShape(50), color = if (on) t.accent else t.surface.copy(alpha = 0.92f),
        contentColor = if (on) t.accentFg else t.fg, border = BorderStroke(1.dp, if (on) t.accent else t.border),
        modifier = Modifier.heightIn(min = 36.dp)) {
        Row(Modifier.padding(horizontal = 14.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            if (dot != null) { Box(Modifier.size(9.dp).clip(CircleShape).background(dot)); Spacer(Modifier.width(6.dp)) }
            Text(label, style = MaterialTheme.typography.labelLarge)
        }
    }
}

// ── Graph ───────────────────────────────────────────────────────────────────

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun GraphView(onOpen: (String) -> Unit) {
    val t = NammaTheme.tokens
    val data = rememberLoaded { it.get("/api/memory/graph") }
    val g = data.value
    if (g == null) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            if (data.error != null) Text(data.error!!, color = t.danger, modifier = Modifier.padding(24.dp)) else CircularProgressIndicator()
        }
        return
    }
    val (nodes, edges) = remember(g) { parseGraph(g) }
    if (nodes.isEmpty()) {
        Column(Modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
            Icon(T.Graph, null, Modifier.size(40.dp), tint = t.fgSubtle)
            Spacer(Modifier.size(12.dp))
            Text("No graph yet", style = MaterialTheme.typography.titleMedium)
            Text("As you chat, your agent links the people, places and projects it learns about. They'll appear here.",
                style = MaterialTheme.typography.bodyMedium, color = t.fgMuted)
        }
        return
    }
    val hidden = remember { mutableStateMapOf<String, Boolean>() }
    val pos by produceState<Map<String, Offset>?>(null, g) { value = withContext(Dispatchers.Default) { layout(nodes, edges) } }
    var selected by remember { mutableStateOf<String?>(null) }
    var size by remember { mutableStateOf(IntSize.Zero) }
    var scale by remember(g) { mutableStateOf(0f) }
    var pan by remember(g) { mutableStateOf(Offset.Zero) }
    val density = LocalDensity.current.density
    val measurer = rememberTextMeasurer()
    val visible = nodes.filter { hidden[it.type] != true }
    val visibleIds = visible.map { it.id }.toSet()
    val shownEdges = edges.filter { it.source in visibleIds && it.target in visibleIds }
    val hood = remember(selected, shownEdges) {
        val s = selected ?: return@remember emptySet<String>()
        buildSet { add(s); shownEdges.forEach { if (it.source == s) add(it.target); if (it.target == s) add(it.source) } }
    }
    val top = remember(visible) { visible.sortedByDescending { it.score + if (it.self) 9 else 0 }.take(14).map { it.id }.toSet() }
    val colors = visible.associate { it.type to typeColor(it.type) }

    // Fit the shown entities to the canvas: on first show, and from the Fit button.
    val fit = {
        val p = pos
        if (p != null) fitView(visible.mapNotNull { p[it.id] }.ifEmpty { p.values.toList() }, size)?.let { (s, o) -> scale = s; pan = o }
    }
    LaunchedEffect(pos, size) { if (scale == 0f) fit() }

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            nodes.groupingBy { it.type }.eachCount().entries
                .sortedWith(compareBy({ TYPE_ORDER.indexOf(it.key).let { i -> if (i < 0) 99 else i } }, { -it.value }))
                .forEach { (type, count) ->
                    val off = hidden[type] == true
                    Pill("${type.replaceFirstChar { it.uppercase() }} $count", false, dot = if (off) t.border else typeColor(type)) { hidden[type] = !off }
                }
        }
        Box(Modifier.weight(1f).fillMaxWidth().onSizeChanged { size = it }) {
            val p = pos
            if (p == null) { CircularProgressIndicator(Modifier.align(Alignment.Center)); return@Box }
            Canvas(
                Modifier.fillMaxSize()
                    .semantics { contentDescription = "Memory graph with ${visible.size} entities and ${shownEdges.size} links. Use the Entities tab for a list." }
                    .pointerInput(g) {
                        detectTransformGestures { centroid, panBy, zoom, _ ->
                            val ns = (scale * zoom).coerceIn(0.1f, 6f)
                            val f = ns / scale.coerceAtLeast(0.0001f)
                            pan = centroid - (centroid - pan) * f + panBy
                            scale = ns
                        }
                    }
                    .pointerInput(g, p, visibleIds) {
                        detectTapGestures { tap ->
                            val world = (tap - pan) / scale.coerceAtLeast(0.0001f)
                            val hit = visible.minByOrNull { n -> p[n.id]?.let { (it - world).getDistance() } ?: Float.MAX_VALUE }
                            val d = hit?.let { n -> p[n.id]?.let { (it - world).getDistance() } } ?: Float.MAX_VALUE
                            selected = if (hit != null && d * scale < 28 * density) (if (selected == hit.id) null else hit.id) else null
                        }
                    },
            ) {
                withTransform({ translate(pan.x, pan.y); scale(scale, scale, Offset.Zero) }) {
                    val inv = 1f / scale.coerceAtLeast(0.0001f)
                    shownEdges.forEach { e ->
                        val a = p[e.source] ?: return@forEach; val b = p[e.target] ?: return@forEach
                        val on = selected == null || (e.source in hood && e.target in hood && (e.source == selected || e.target == selected))
                        drawLine(if (on) t.fgMuted.copy(alpha = if (selected != null) 0.85f else 0.45f) else t.border.copy(alpha = 0.35f),
                            a, b, strokeWidth = (if (on && selected != null) 2.2f else 1.2f) * density * inv)
                    }
                    visible.forEach { n ->
                        val c = p[n.id] ?: return@forEach
                        val on = selected == null || n.id in hood
                        val r = ((if (n.self) 12f else 6f) + n.score.toFloat().coerceIn(0f, 1f) * 14f) * density * inv.coerceAtMost(1.6f)
                        drawCircle((colors[n.type] ?: t.fgSubtle).copy(alpha = if (on) 1f else 0.25f), r, c)
                        if (n.self || n.id == selected) drawCircle(if (n.id == selected) t.fg else t.accent, r + 2 * density * inv, c, style = Stroke(2f * density * inv))
                    }
                }
                // Labels in screen space so they stay readable at any zoom.
                visible.forEach { n ->
                    val c = p[n.id] ?: return@forEach
                    val want = n.self || n.id == selected || (selected != null && n.id in hood) || (selected == null && (n.id in top || scale > 1.4f))
                    if (!want) return@forEach
                    val sc = c * scale + pan
                    if (sc.x < -100 || sc.y < -40 || sc.x > size.width + 100 || sc.y > size.height + 40) return@forEach
                    val text = if (n.label.length > 26) n.label.take(25) + "…" else n.label
                    val lay = measurer.measure(text, TextStyle(fontSize = 12.sp, fontWeight = if (n.self || n.id == selected) FontWeight.SemiBold else FontWeight.Medium, color = t.fg))
                    val r = ((if (n.self) 12f else 6f) + n.score.toFloat().coerceIn(0f, 1f) * 14f) * density * (scale.coerceAtMost(1.6f) / scale.coerceAtLeast(0.0001f)) * scale
                    val tl = Offset(sc.x - lay.size.width / 2f, sc.y + r + 3 * density)
                    drawRoundRect(t.bg.copy(alpha = 0.78f), topLeft = tl - Offset(4 * density, 1 * density),
                        size = androidx.compose.ui.geometry.Size(lay.size.width + 8 * density, lay.size.height + 2 * density),
                        cornerRadius = androidx.compose.ui.geometry.CornerRadius(4 * density))
                    drawText(lay, topLeft = tl)
                }
                // Relation names along the selected entity's links.
                if (selected != null) shownEdges.filter { it.source == selected || it.target == selected }.forEach { e ->
                    val a = p[e.source] ?: return@forEach; val b = p[e.target] ?: return@forEach
                    val mid = ((a + b) / 2f) * scale + pan
                    val lay = measurer.measure(e.rel, TextStyle(fontSize = 10.sp, color = t.fgMuted))
                    drawText(lay, topLeft = Offset(mid.x - lay.size.width / 2f, mid.y - lay.size.height / 2f))
                }
            }
            // Zoom controls, like the desktop canvas.
            // Above the floating capsule bar (≈ 96dp tall with its margin).
            Column(Modifier.align(Alignment.BottomEnd).padding(end = 12.dp, bottom = 108.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                CanvasButton(T.ZoomIn, "Zoom in") { zoomAround(size, 1.3f, scale, pan) { s, pp -> scale = s; pan = pp } }
                CanvasButton(T.ZoomOut, "Zoom out") { zoomAround(size, 1 / 1.3f, scale, pan) { s, pp -> scale = s; pan = pp } }
                CanvasButton(T.FocusCentered, "Fit the graph") { selected = null; fit() }
            }
            selected?.let { id ->
                val n = nodes.firstOrNull { it.id == id }
                if (n != null) Surface(
                    onClick = { onOpen(id) }, shape = RoundedCornerShape(14.dp), color = t.surfaceRaised, border = BorderStroke(1.dp, t.border),
                    shadowElevation = 6.dp, modifier = Modifier.align(Alignment.BottomStart).padding(start = 12.dp, bottom = 108.dp).fillMaxWidth(0.72f),
                ) {
                    Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(12.dp).clip(CircleShape).background(typeColor(n.type)))
                        Spacer(Modifier.width(10.dp))
                        Column(Modifier.weight(1f)) {
                            Text(n.label, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Text("${n.type} · ${hood.size - 1} links · tap for details", style = MaterialTheme.typography.labelSmall, color = t.fgMuted)
                        }
                        Icon(T.ChevronRight, null, tint = t.fgSubtle)
                    }
                }
            }
        }
    }
}

/**
 * The scale and pan that centre [points] (layout coordinates) in a canvas of [size] with a margin,
 * or null before the canvas is measured. Used on first show and by the Fit button.
 */
internal fun fitView(points: List<Offset>, size: IntSize): Pair<Float, Offset>? {
    if (size == IntSize.Zero || points.isEmpty()) return null
    val minX = points.minOf { it.x }; val maxX = points.maxOf { it.x }
    val minY = points.minOf { it.y }; val maxY = points.maxOf { it.y }
    val w = (maxX - minX).coerceAtLeast(1f); val h = (maxY - minY).coerceAtLeast(1f)
    val s = min(size.width / (w + 160f), size.height / (h + 160f)).coerceIn(0.15f, 3f)
    return s to Offset(size.width / 2f - (minX + maxX) / 2f * s, size.height / 2f - (minY + maxY) / 2f * s)
}

private fun zoomAround(size: IntSize, f: Float, scale: Float, pan: Offset, set: (Float, Offset) -> Unit) {
    val c = Offset(size.width / 2f, size.height / 2f)
    val ns = (scale * f).coerceIn(0.1f, 6f)
    set(ns, c - (c - pan) * (ns / scale.coerceAtLeast(0.0001f)))
}

@Composable
private fun CanvasButton(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, onClick: () -> Unit) {
    val t = NammaTheme.tokens
    Surface(onClick = onClick, shape = RoundedCornerShape(12.dp), color = t.surfaceRaised, border = BorderStroke(1.dp, t.border), shadowElevation = 3.dp,
        modifier = Modifier.size(44.dp)) {
        Box(contentAlignment = Alignment.Center) { Icon(icon, label, Modifier.size(20.dp), tint = t.fg) }
    }
}

// ── Ranked entities ─────────────────────────────────────────────────────────

@Composable
private fun RankedView(onOpen: (String) -> Unit) {
    val t = NammaTheme.tokens
    val data = rememberLoaded { it.get("/api/memory/graph/ranked?limit=200").objs("items") }
    var filter by rememberSaveable { mutableStateOf("") }
    Body(data) { items ->
        val q = filter.trim().lowercase()
        val shown = if (q.isEmpty()) items else items.filter { (it.s("name") + " " + it.s("type")).lowercase().contains(q) }
        LazyColumn(contentPadding = PaddingValues(bottom = 140.dp)) {
            item {
                OutlinedTextField(filter, { filter = it }, singleLine = true, label = { Text("Filter entities") }, leadingIcon = { Icon(T.Search, null) },
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp))
            }
            if (shown.isEmpty()) item { Text("No entities yet.", color = t.fgMuted, modifier = Modifier.padding(20.dp)) }
            items(shown, key = { it.s("id") }) { e ->
                val score = (e.d("score") ?: 0.0)
                Row(Modifier.fillMaxWidth().clickable(onClickLabel = "Open ${e.s("name")}") { onOpen(e.s("id")) }.padding(horizontal = 20.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(12.dp).clip(CircleShape).background(typeColor(e.s("type"))))
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text(e.s("name") + if (e.b("is_self")) "  (you)" else "", style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(listOf(e.s("type"), "${e.i("degree")} links", "${e.i("facts")} facts").joinToString(" · "),
                            style = MaterialTheme.typography.labelSmall, color = t.fgMuted)
                    }
                    Box(Modifier.width(56.dp).size(56.dp, 6.dp).clip(RoundedCornerShape(3.dp)).background(t.border)) {
                        Box(Modifier.fillMaxWidth(score.toFloat().coerceIn(0.02f, 1f)).size(56.dp, 6.dp).background(t.accent))
                    }
                }
            }
        }
    }
}

// ── Core memory ─────────────────────────────────────────────────────────────

@Composable
private fun CoreView() {
    val t = NammaTheme.tokens
    val actions = rememberActions()
    val core = rememberLoaded { it.get("/api/memory/core") }
    var adding by remember { mutableStateOf<String?>(null) }
    Body(core) { c ->
        LazyColumn(contentPadding = PaddingValues(bottom = 140.dp)) {
            listOf("user" to "About you", "agent" to "How it works with you").forEach { (block, label) ->
                val b = c.o(block)
                item(key = "h-$block") {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        SectionLabel("$label · ${b.i("pct")}% full", Modifier.weight(1f))
                        IconButton(onClick = { adding = block }) { Icon(T.Plus, "Add to $label") }
                    }
                }
                val entries = b.objs("entries")
                if (entries.isEmpty()) item(key = "e-$block") { Text("Empty.", modifier = Modifier.padding(horizontal = 20.dp), color = t.fgMuted) }
                items(entries, key = { "c-$block-" + it.s("id") }) { e ->
                    ListRow(e.s("text").ifBlank { e.s("content") }, null,
                        trailing = { IconButton(onClick = { actions.run(after = { core.reload() }) { it.post("/api/memory/core", jsonOf("block" to block, "action" to "remove", "entry_id" to e.i("id"))) } }) { Icon(T.Trash, "Remove") } })
                }
            }
        }
    }
    adding?.let { block ->
        TextInputDialog("Add to core memory", "Fact", multiline = true, confirm = "Add",
            supporting = if (block == "user") "Something your agent should always know about you." else "A standing instruction for how it should work with you.",
            onConfirm = { text -> actions.run("Saved", after = { core.reload() }) { it.post("/api/memory/core", jsonOf("block" to block, "action" to "add", "text" to text)) } },
            onDismiss = { adding = null })
    }
}

// ── Search ──────────────────────────────────────────────────────────────────

@Composable
private fun SearchView(onOpen: (String) -> Unit) {
    val t = NammaTheme.tokens
    val app = LocalApp.current
    val actions = rememberActions()
    var query by rememberSaveable { mutableStateOf("") }
    var results by remember { mutableStateOf<List<JsonObject>?>(null) }
    var ents by remember { mutableStateOf<List<JsonObject>>(emptyList()) }
    fun search() = actions.run { api ->
        results = api.post("/api/memory/recall", jsonOf("query" to query, "top_k" to 12)).objs("results")
        ents = api.get("/api/memory/graph/search?q=" + java.net.URLEncoder.encode(query, "UTF-8") + "&limit=8").objs("entities")
    }
    LazyColumn(contentPadding = PaddingValues(bottom = 140.dp)) {
        item {
            OutlinedTextField(query, { query = it }, label = { Text("Ask your memory") }, singleLine = true, leadingIcon = { Icon(T.Search, null) },
                trailingIcon = { TextButton(onClick = { search() }, enabled = query.isNotBlank() && app.link.value != null) { Text("Search") } },
                modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp))
        }
        if (ents.isNotEmpty()) {
            item { SectionLabel("Entities") }
            item {
                @OptIn(ExperimentalLayoutApi::class)
                FlowRow(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    ents.forEach { e -> Pill(e.s("name"), false, dot = typeColor(e.s("type"))) { onOpen(e.s("id")) } }
                }
            }
        }
        results?.let { list ->
            item { SectionLabel("Facts") }
            if (list.isEmpty()) item { Text("Nothing found.", color = t.fgMuted, modifier = Modifier.padding(horizontal = 20.dp)) }
            items(list) { r ->
                ListRow(r.s("text"), listOf(r.s("kind"), r.s("source"), relativeTime(parseTime(r.s("created_at")))).filter { it.isNotBlank() }.joinToString(" · "),
                    maxSubtitleLines = 1)
            }
        }
    }
}

// ── One entity ──────────────────────────────────────────────────────────────

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun EntitySheet(id: String, onClose: () -> Unit, onOpen: (String) -> Unit) {
    val t = NammaTheme.tokens
    val data = rememberLoaded(id) { it.get("/api/memory/graph/entity/" + java.net.URLEncoder.encode(id, "UTF-8")) }
    ModalBottomSheet(onDismissRequest = onClose, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = false),
        containerColor = t.surfaceRaised, contentColor = t.fg) {
        val d = data.value
        if (d == null) { Box(Modifier.fillMaxWidth().padding(40.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }; return@ModalBottomSheet }
        if (!d.b("ok", true)) { Text(d.s("error").ifBlank { "Couldn't load that entity." }, Modifier.padding(24.dp), color = t.danger); return@ModalBottomSheet }
        val e = d.o("entity")
        LazyColumn(contentPadding = PaddingValues(bottom = 32.dp)) {
            item {
                Row(Modifier.padding(horizontal = 20.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(14.dp).clip(CircleShape).background(typeColor(e.s("type"))))
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text(e.s("name"), style = MaterialTheme.typography.headlineSmall)
                        Text(e.s("type") + if (e.b("is_self")) " · you" else "", style = MaterialTheme.typography.labelMedium, color = t.fgMuted)
                    }
                }
            }
            val aliases = e["aliases"].let { a -> (a as? kotlinx.serialization.json.JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content ?: (it as? JsonObject)?.s("name") } } ?: emptyList()
            if (aliases.isNotEmpty()) item {
                Text("Also known as " + aliases.joinToString(", "), style = MaterialTheme.typography.bodyMedium, color = t.fgMuted,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 4.dp))
            }
            val attrs = e.o("attributes")
            if (attrs.isNotEmpty()) {
                item { SectionLabel("Attributes") }
                items(attrs.entries.toList()) { (k, v) ->
                    ListRow(k.replace('_', ' ').replaceFirstChar { it.uppercase() }, (v as? JsonPrimitive)?.content ?: v.toString(), maxSubtitleLines = 3)
                }
            }
            val edges = d.objs("edges")
            if (edges.isNotEmpty()) {
                item { SectionLabel("Links (${edges.size})") }
                items(edges) { ed ->
                    val other = ed.o("other")
                    val rel = ed.s("rel").replace('_', ' ')
                    val out = ed.s("direction") != "in"
                    val gone = ed.s("expired_at").isNotBlank()
                    Row(Modifier.fillMaxWidth().clickable(enabled = other.s("id").isNotBlank(), onClickLabel = "Open ${other.s("name")}") { onOpen(other.s("id")) }
                        .padding(horizontal = 20.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(if (out) "$rel →" else "← $rel", style = MaterialTheme.typography.labelLarge, color = t.fgMuted, modifier = Modifier.width(120.dp),
                            maxLines = 2)
                        Box(Modifier.size(10.dp).clip(CircleShape).background(typeColor(other.s("type"))))
                        Spacer(Modifier.width(8.dp))
                        Text(other.s("name") + if (gone) " (superseded)" else "", style = MaterialTheme.typography.bodyLarge,
                            color = if (gone) t.fgSubtle else t.fg, modifier = Modifier.weight(1f))
                        Icon(T.ChevronRight, null, tint = t.fgSubtle, modifier = Modifier.size(18.dp))
                    }
                }
            }
            val facts = d.objs("facts")
            if (facts.isNotEmpty()) {
                item { SectionLabel("Where this comes from") }
                items(facts) { f ->
                    ListRow(f.s("text"), listOf(f.s("kind"), relativeTime(parseTime(f.s("created_at"))), if (f.b("expired")) "superseded" else "")
                        .filter { it.isNotBlank() }.joinToString(" · "), maxSubtitleLines = 1)
                }
            }
        }
    }
}
