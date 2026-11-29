package com.namma.agent.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.height
import androidx.compose.ui.layout.SubcomposeLayout
import androidx.compose.ui.unit.Constraints
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import coil.ImageLoader
import coil.compose.AsyncImage
import coil.request.ImageRequest
import com.namma.agent.ui.theme.Gelasio
import com.namma.agent.ui.theme.MonoStyle
import androidx.compose.ui.text.TextStyle

// ── Model ───────────────────────────────────────────────────────────────────

sealed interface MdBlock {
    data class Heading(val level: Int, val text: String) : MdBlock
    data class Paragraph(val text: String) : MdBlock
    /** [closed] is false for a fence still being written (a streaming reply): diagrams wait for it. */
    data class Code(val lang: String, val code: String, val closed: Boolean = true) : MdBlock
    data class Quote(val text: String) : MdBlock
    data class Bullets(val items: List<Pair<String, String>>, val ordered: Boolean) : MdBlock
    data class Table(val header: List<String>, val rows: List<List<String>>) : MdBlock
    data class Image(val alt: String, val url: String) : MdBlock
    data class Math(val tex: String) : MdBlock
    data object Rule : MdBlock
}

private val headingRe = Regex("""^\s{0,3}(#{1,6})\s*(.+?)\s*#*\s*$""")
private val bulletRe = Regex("""^(\s*)([-*+•])\s+(.*)$""")
private val orderedRe = Regex("""^(\s*)(\d{1,3})[.)]\s+(.*)$""")
private val ruleRe = Regex("""^\s{0,3}([-*_])(\s*\1){2,}\s*$""")
private val tableSepRe = Regex("""^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$""")
private val imageLineRe = Regex("""^\s*!\[([^\]]*)]\(([^)\s]+)(?:\s+"[^"]*")?\)\s*$""")

fun parseMarkdown(src: String): List<MdBlock> {
    val lines = src.replace("\r\n", "\n").split("\n")
    val out = mutableListOf<MdBlock>()
    var i = 0
    val para = StringBuilder()
    fun flush() {
        if (para.isNotBlank()) out += MdBlock.Paragraph(para.toString().trim())
        para.clear()
    }
    while (i < lines.size) {
        val line = lines[i]
        val trimmed = line.trimStart()
        when {
            trimmed.startsWith("```") || trimmed.startsWith("~~~") -> {
                flush()
                val fence = trimmed.take(3)
                val lang = trimmed.drop(3).trim().lowercase()
                val body = StringBuilder()
                i++
                while (i < lines.size && !lines[i].trimStart().startsWith(fence)) {
                    body.append(lines[i]).append('\n'); i++
                }
                out += MdBlock.Code(lang, body.toString().trimEnd('\n'), closed = i < lines.size)
            }
            line.isBlank() -> flush()
            trimmed.startsWith("$$") || trimmed.startsWith("\\[") -> {
                // A display formula: $$…$$ / \[…\] on one line or spread over several.
                val close = if (trimmed.startsWith("$$")) "$$" else "\\]"
                val first = trimmed.drop(2)
                val sameLine = first.trimEnd().let { it.endsWith(close) && it.length >= close.length }
                if (sameLine && first.trimEnd().removeSuffix(close).contains(close)) {
                    // "$$a$$ and $$b$$": inline maths in a paragraph, not a block
                    if (para.isNotEmpty()) para.append('\n'); para.append(line.trimEnd())
                } else {
                    flush()
                    val body = StringBuilder()
                    if (sameLine) body.append(first.trimEnd().removeSuffix(close)) else {
                        body.append(first).append('\n'); i++
                        while (i < lines.size) {
                            val l = lines[i].trimEnd()
                            if (l.endsWith(close)) { body.append(l.removeSuffix(close)); break }
                            body.append(l).append('\n'); i++
                        }
                    }
                    out += MdBlock.Math(body.toString().trim())
                }
            }
            ruleRe.matches(line) && para.isEmpty() -> { flush(); out += MdBlock.Rule }
            headingRe.matches(line) -> {
                flush()
                val m = headingRe.find(line)!!
                out += MdBlock.Heading(m.groupValues[1].length, m.groupValues[2])
            }
            imageLineRe.matches(line) -> {
                flush()
                val m = imageLineRe.find(line)!!
                out += MdBlock.Image(m.groupValues[1], m.groupValues[2])
            }
            trimmed.startsWith(">") -> {
                flush()
                val q = StringBuilder()
                while (i < lines.size && lines[i].trimStart().startsWith(">")) {
                    q.append(lines[i].trimStart().removePrefix(">").removePrefix(" ")).append('\n'); i++
                }
                out += MdBlock.Quote(q.toString().trim()); continue
            }
            bulletRe.matches(line) || orderedRe.matches(line) -> {
                flush()
                val ordered = orderedRe.matches(line)
                val items = mutableListOf<Pair<String, String>>()
                while (i < lines.size) {
                    val l = lines[i]
                    val b = bulletRe.find(l); val o = orderedRe.find(l)
                    when {
                        o != null && ordered -> items += (o.groupValues[2] + ".") to (indent(o.groupValues[1]) + o.groupValues[3])
                        b != null -> items += (if (b.groupValues[1].length >= 2) "◦" else "•") to (indent(b.groupValues[1]) + b.groupValues[3])
                        o != null -> items += (o.groupValues[2] + ".") to o.groupValues[3]
                        l.isNotBlank() && l.startsWith("  ") && items.isNotEmpty() -> {
                            val (mk, t) = items.removeAt(items.lastIndex); items += mk to (t + " " + l.trim())
                        }
                        else -> break
                    }
                    i++
                }
                out += MdBlock.Bullets(items, ordered); continue
            }
            line.contains('|') && i + 1 < lines.size && tableSepRe.matches(lines[i + 1]) -> {
                flush()
                val header = cells(line)
                i += 2
                val rows = mutableListOf<List<String>>()
                while (i < lines.size && lines[i].contains('|') && lines[i].isNotBlank()) {
                    rows += cells(lines[i]).let { r -> (r + List(maxOf(0, header.size - r.size)) { "" }).take(header.size) }
                    i++
                }
                out += MdBlock.Table(header, rows); continue
            }
            else -> {
                if (para.isNotEmpty()) para.append('\n')
                para.append(line.trimEnd())
            }
        }
        i++
    }
    flush()
    return out
}

private fun indent(ws: String) = if (ws.length >= 2) " " else ""

private fun cells(row: String): List<String> {
    var s = row.trim().replace("\\|", "\u0000")
    if (s.startsWith("|")) s = s.drop(1)
    if (s.endsWith("|")) s = s.dropLast(1)
    return s.split("|").map { it.trim().replace("\u0000", "|") }
}

// ── Inline ──────────────────────────────────────────────────────────────────

private val inlineRe = Regex(
    """(`[^`\n]+`)|(\*\*(?=\S)(.+?)(?<=\S)\*\*)|(__(?=\S)(.+?)(?<=\S)__)|(~~(.+?)~~)|(!?\[([^\]]*)]\(([^)\s]+)\))|(\*(?=[^\s*])([^*\n]+?)(?<=\S)\*)|((?<![\w])_(?=\S)([^_\n]+?)(?<=\S)_(?![\w]))|(https?://[^\s)<>]+)"""
)

data class InlineColors(val link: Color, val codeBg: Color, val codeFg: Color)

fun inlineMarkdown(text: String, c: InlineColors, resolve: (String) -> String): AnnotatedString = buildAnnotatedString {
    appendInline(text, c, resolve)
}

private fun AnnotatedString.Builder.appendInline(text: String, c: InlineColors, resolve: (String) -> String) {
    var pos = 0
    for (m in inlineRe.findAll(text)) {
        if (m.range.first > pos) append(text.substring(pos, m.range.first))
        val g = m.groups
        when {
            g[1] != null -> withStyle(SpanStyle(fontFamily = FontFamily.Monospace, background = c.codeBg, color = c.codeFg)) {
                append(" " + g[1]!!.value.trim('`') + " ")
            }
            g[2] != null -> withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { appendInline(g[3]!!.value, c, resolve) }
            g[4] != null -> withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { appendInline(g[5]!!.value, c, resolve) }
            g[6] != null -> withStyle(SpanStyle(textDecoration = TextDecoration.LineThrough)) { appendInline(g[7]!!.value, c, resolve) }
            g[8] != null -> {
                val label = g[9]!!.value.ifBlank { g[10]!!.value }
                withLink(LinkAnnotation.Url(resolve(g[10]!!.value), TextLinkStyles(SpanStyle(color = c.link, textDecoration = TextDecoration.Underline)))) {
                    append(label)
                }
            }
            g[11] != null -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { appendInline(g[12]!!.value, c, resolve) }
            g[13] != null -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { appendInline(g[14]!!.value, c, resolve) }
            g[15] != null -> withLink(LinkAnnotation.Url(g[15]!!.value, TextLinkStyles(SpanStyle(color = c.link, textDecoration = TextDecoration.Underline)))) {
                append(g[15]!!.value)
            }
        }
        pos = m.range.last + 1
    }
    if (pos < text.length) append(text.substring(pos))
}

// ── Rendering ───────────────────────────────────────────────────────────────

/** What a message needs from its surroundings: URL resolution, auth'd images, question cards. */
class MdEnv(
    val resolve: (String) -> String,
    val imageLoader: ImageLoader?,
    val onImage: ((String) -> Unit)? = null,
)

val LocalMdEnv = staticCompositionLocalOf { MdEnv({ it }, null) }

/** Renders fences of a given language (e.g. "question") with a custom composable. */
val LocalFenceRenderers = staticCompositionLocalOf<Map<String, @Composable (String) -> Unit>> { emptyMap() }

@Composable
fun Markdown(text: String, modifier: Modifier = Modifier, color: Color = MaterialTheme.colorScheme.onSurface) {
    val blocks = remember(text) { parseMarkdown(text) }
    val env = LocalMdEnv.current
    val fences = LocalFenceRenderers.current
    val scheme = MaterialTheme.colorScheme
    val colors = remember(scheme) { InlineColors(scheme.primary, scheme.surfaceContainerHighest, scheme.onSurface) }
    Column(modifier, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        blocks.forEach { b ->
            when (b) {
                is MdBlock.Heading -> RichText(
                    b.text,
                    style = when (b.level) {
                        1 -> MaterialTheme.typography.headlineSmall
                        2 -> MaterialTheme.typography.titleLarge
                        3 -> MaterialTheme.typography.titleMedium
                        else -> MaterialTheme.typography.titleSmall
                    },
                    color = color, colors = colors, resolve = env.resolve,
                    modifier = Modifier.semantics { heading() }.padding(top = if (b.level <= 2) 4.dp else 0.dp),
                )
                is MdBlock.Paragraph -> RichText(b.text, MaterialTheme.typography.bodyLarge, color, colors, env.resolve)
                is MdBlock.Math -> MathBlock(b.tex)
                is MdBlock.Code -> {
                    val custom = fences[b.lang]
                    when {
                        custom != null -> custom(b.code)
                        b.lang == "mermaid" -> if (b.closed) MermaidBlock(b.code) else MermaidPending()
                        b.lang == "math" || b.lang == "latex" || b.lang == "tex" || b.lang == "katex" -> MathBlock(b.code)
                        else -> CodeBlock(b.lang, b.code)
                    }
                }
                is MdBlock.Quote -> Row(Modifier.fillMaxWidth()) {
                    Box(Modifier.width(3.dp).heightIn(min = 22.dp).background(scheme.primary.copy(alpha = 0.6f), RoundedCornerShape(2.dp)))
                    Spacer(Modifier.width(12.dp))
                    Markdown(b.text, Modifier.weight(1f), color = scheme.onSurfaceVariant)
                }
                is MdBlock.Bullets -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    b.items.forEach { (marker, t) ->
                        Row {
                            Text(marker, style = MaterialTheme.typography.bodyLarge, color = scheme.primary,
                                modifier = Modifier.widthIn(min = if (b.ordered) 26.dp else 18.dp))
                            RichText(t, MaterialTheme.typography.bodyLarge, color, colors, env.resolve, Modifier.weight(1f))
                        }
                    }
                }
                is MdBlock.Table -> MdTable(b, colors, env.resolve)
                is MdBlock.Image -> MdImage(b.alt, env.resolve(b.url), env)
                MdBlock.Rule -> HorizontalDivider(color = scheme.outlineVariant)
            }
        }
    }
}

/**
 * Text that may hold maths. No maths → a native Text. Only simple inline maths →
 * still native, with the maths turned into Unicode (`x²`, `a/b`, `≤`). Anything
 * that needs typesetting → KaTeX in a passive WebView (the desktop's renderer).
 */
@Composable
private fun RichText(text: String, style: TextStyle, color: Color, colors: InlineColors, resolve: (String) -> String, modifier: Modifier = Modifier) {
    val plan = remember(text) { mathPlan(text) }
    when (plan) {
        null -> Text(inlineMarkdown(text, colors, resolve), style = style, color = color, modifier = modifier)
        is MathPlan.Native -> Text(
            buildAnnotatedString {
                plan.parts.forEach { p ->
                    when (p) {
                        is InlinePart.Text -> append(inlineMarkdown(p.text, colors, resolve))
                        is InlinePart.Math -> withStyle(SpanStyle(fontFamily = Gelasio)) { append(p.tex) }
                    }
                }
            },
            style = style, color = color, modifier = modifier,
        )
        MathPlan.Web -> MathParagraph(text, { inlineHtml(it, resolve) }, modifier)
    }
}

private sealed interface MathPlan {
    /** Math parts already converted to Unicode. */
    data class Native(val parts: List<InlinePart>) : MathPlan
    data object Web : MathPlan
}

private fun mathPlan(text: String): MathPlan? {
    if (!text.contains('$') && !text.contains("\\(") && !text.contains("\\[")) return null
    val parts = splitInlineMath(text)
    if (parts.none { it is InlinePart.Math }) return null
    val native = parts.map { p ->
        if (p is InlinePart.Math) { if (p.display) return MathPlan.Web; InlinePart.Math(simpleTex(p.tex) ?: return MathPlan.Web) } else p
    }
    return MathPlan.Native(native)
}

@Composable
fun CodeBlock(lang: String, code: String) {
    val clipboard = LocalClipboardManager.current
    val scheme = MaterialTheme.colorScheme
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(scheme.surfaceContainerHighest)
            .border(1.dp, scheme.outlineVariant, RoundedCornerShape(14.dp)),
    ) {
        Row(Modifier.fillMaxWidth().padding(start = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(if (lang.isBlank()) "code" else lang, style = MaterialTheme.typography.labelMedium, color = scheme.onSurfaceVariant, modifier = Modifier.weight(1f))
            IconButton(onClick = { clipboard.setText(AnnotatedString(code)) }) {
                Icon(T.Copy, contentDescription = "Copy code", modifier = Modifier.size(18.dp))
            }
        }
        Text(
            code, style = MonoStyle, color = scheme.onSurface,
            modifier = Modifier.horizontalScroll(rememberScrollState()).padding(start = 14.dp, end = 14.dp, bottom = 14.dp),
        )
    }
}

/**
 * A real grid: every column is as wide as its widest cell (wrapping past 240dp),
 * so rows line up; when the table is narrower than the screen the columns grow
 * to fill it, and every row's stripe spans the whole table. Wider tables scroll
 * sideways inside their frame. Inline maths in cells is shown natively.
 */
@Composable
private fun MdTable(t: MdBlock.Table, colors: InlineColors, resolve: (String) -> String) {
    val scheme = MaterialTheme.colorScheme
    val headStyle = MaterialTheme.typography.labelLarge
    val bodyStyle = MaterialTheme.typography.bodyMedium
    val cols = t.header.size.coerceAtLeast(1)
    val rows = remember(t) { listOf(t.header) + t.rows.map { r -> (r + List(maxOf(0, cols - r.size)) { "" }).take(cols) } }
    val texts = remember(t, colors) { rows.map { r -> r.map { cellText(it, colors, resolve) } } }
    val shape = RoundedCornerShape(12.dp)
    BoxWithConstraints(Modifier.fillMaxWidth().clip(shape).border(1.dp, scheme.outlineVariant, shape)) {
        val available = constraints.maxWidth
        Box(Modifier.horizontalScroll(rememberScrollState())) {
            SubcomposeLayout { _ ->
                val pad = 10.dp.roundToPx()
                val minCol = 72.dp.roundToPx()
                val maxCol = 240.dp.roundToPx()
                // 1) natural width of every cell, capped so long text wraps
                val natural = IntArray(cols)
                rows.forEachIndexed { ri, r ->
                    r.indices.forEach { ci ->
                        val m = subcompose("m$ri-$ci") { Text(texts[ri][ci], style = if (ri == 0) headStyle else bodyStyle, softWrap = false,
                            modifier = Modifier.clearAndSetSemantics {}) }.first()   // measuring copy: invisible to TalkBack
                        natural[ci] = maxOf(natural[ci], (m.maxIntrinsicWidth(Constraints.Infinity) + 2 * pad).coerceIn(minCol, maxCol))
                    }
                }
                // 2) fit the frame: grow columns when the table is narrower; when it's wider,
                //    shrink them (text wraps) down to a readable minimum, and only then scroll
                val sum = natural.sum().coerceAtLeast(1)
                val fitMin = 96.dp.roundToPx()
                val widths = when {
                    available == Constraints.Infinity -> natural
                    sum < available -> {
                        val extra = available - sum
                        IntArray(cols) { natural[it] + extra * natural[it] / sum }.also { w -> w[cols - 1] += available - w.sum() }
                    }
                    cols * fitMin <= available -> {
                        // Columns already at the minimum keep it; the rest share what's left by natural width.
                        val w = IntArray(cols) { natural[it] }
                        repeat(3) {
                            val fixed = w.filter { it <= fitMin }.sum()
                            val flexNat = natural.indices.filter { w[it] > fitMin }.sumOf { natural[it] }.coerceAtLeast(1)
                            val room = available - fixed
                            natural.indices.filter { w[it] > fitMin }.forEach { i -> w[i] = maxOf(fitMin, room * natural[i] / flexNat) }
                        }
                        w.also { it[cols - 1] += available - it.sum() }
                    }
                    else -> natural
                }
                val total = widths.sum()
                // 3) the rows, every cell at its column's width, stripes across the full table
                val placed = rows.mapIndexed { ri, r ->
                    subcompose("r$ri") {
                        val bg = when { ri == 0 -> scheme.surfaceContainerHigh; ri % 2 == 0 -> scheme.surfaceContainerLow; else -> Color.Transparent }
                        Row(Modifier.width(total.toDp()).background(bg).height(IntrinsicSize.Min)) {
                            r.indices.forEach { ci ->
                                Text(texts[ri][ci], style = if (ri == 0) headStyle else bodyStyle,
                                    modifier = Modifier.width(widths[ci].toDp()).padding(pad.toDp()))
                            }
                        }
                    }.first().measure(Constraints())
                }
                layout(total, placed.sumOf { it.height }) {
                    var y = 0
                    placed.forEach { it.place(0, y); y += it.height }
                }
            }
        }
    }
}

/** A table cell: inline Markdown, with simple maths turned into Unicode (no WebViews in a grid). */
private fun cellText(text: String, colors: InlineColors, resolve: (String) -> String): AnnotatedString {
    val plan = mathPlan(text)
    if (plan !is MathPlan.Native) {
        // Plain text, or maths too complex to draw natively: show the TeX source without its dollars.
        val shown = if (plan == MathPlan.Web) splitInlineMath(text).joinToString("") { p ->
            when (p) { is InlinePart.Text -> p.text; is InlinePart.Math -> p.tex }
        } else text
        return inlineMarkdown(shown, colors, resolve)
    }
    return buildAnnotatedString {
        plan.parts.forEach { p ->
            when (p) {
                is InlinePart.Text -> append(inlineMarkdown(p.text, colors, resolve))
                is InlinePart.Math -> withStyle(SpanStyle(fontFamily = Gelasio)) { append(p.tex) }
            }
        }
    }
}

@Composable
private fun MdImage(alt: String, url: String, env: MdEnv) {
    val ctx = LocalContext.current
    val req = remember(url) { ImageRequest.Builder(ctx).data(url).crossfade(true).build() }
    val m = Modifier.fillMaxWidth().heightIn(min = 80.dp, max = 420.dp).clip(RoundedCornerShape(14.dp))
        .background(MaterialTheme.colorScheme.surfaceContainerHigh)
        .let { mod -> env.onImage?.let { cb -> mod.clickable(onClickLabel = "Open image") { cb(url) } } ?: mod }
    if (env.imageLoader != null) {
        AsyncImage(model = req, imageLoader = env.imageLoader, contentDescription = alt.ifBlank { "Image" }, contentScale = ContentScale.Fit, modifier = m)
    } else {
        AsyncImage(model = req, contentDescription = alt.ifBlank { "Image" }, contentScale = ContentScale.Fit, modifier = m)
    }
    if (alt.isNotBlank()) Text(alt, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
}
