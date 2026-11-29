package com.namma.agent.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.namma.agent.data.JsonCodec
import com.namma.agent.data.a
import com.namma.agent.data.b
import com.namma.agent.data.jsonOf
import com.namma.agent.data.o
import com.namma.agent.data.obj
import com.namma.agent.data.s
import com.namma.agent.data.strings
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** Answered / graded state of one card, from the chat history or live events. */
data class QuestionState(
    val answered: Boolean,
    val response: String = "",
    val correct: Boolean? = null,
    val feedback: String = "",
    val expected: String = "",
    val explanation: String = "",
)

private val LETTERS = "ABCDEFGHIJ"
private val LABELS = mapOf(
    "single" to "Choose one", "multi" to "Choose all that apply", "true_false" to "True or false",
    "numeric" to "Number", "fill_blank" to "Fill in the blank", "ordering" to "Put in order",
    "short" to "Short answer", "descriptive" to "Explain in your words", "code" to "Write code",
)

/**
 * The Learning Room's question card, native: radio / checkbox / reorder / text
 * inputs, a confidence pick, an optional hint. Answering sends the same
 * `[answer q=…] {json}` message the web card sends, so grading is identical.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun QuestionCard(source: String, state: QuestionState?, enabled: Boolean, onSubmit: (text: String) -> Unit) {
    val q = remember(source) { runCatching { JsonCodec.parseToJsonElement(source).obj() }.getOrNull() }
    if (q == null || q.s("qtype").isBlank()) { CodeBlock("question", source); return }
    val qid = q.s("id")
    val type = q.s("qtype")
    val options = q.a("options").strings()
    val survey = q.b("survey")
    val started = remember { System.currentTimeMillis() }

    var single by rememberSaveable(qid) { mutableStateOf(-1) }
    val multi = remember(qid) { mutableStateListOf<Int>() }
    val order = remember(qid) { mutableStateListOf<Int>().apply { addAll(options.indices) } }
    var text by rememberSaveable(qid) { mutableStateOf("") }
    var conf by rememberSaveable(qid) { mutableStateOf("") }
    var hintOpen by rememberSaveable(qid) { mutableStateOf(false) }
    var sentLocally by rememberSaveable(qid) { mutableStateOf(false) }
    val locked = state?.answered == true || sentLocally || !enabled

    val value: Any? = when (type) {
        "single", "true_false" -> single.takeIf { it >= 0 }
        "multi" -> multi.toList().sorted().takeIf { it.isNotEmpty() }
        "ordering" -> order.toList()
        else -> text.trim().ifEmpty { null }
    }
    val ready = value != null && (survey || conf.isNotEmpty())
    val scheme = MaterialTheme.colorScheme
    val border = when (state?.correct) { true -> scheme.tertiary; false -> scheme.error; null -> scheme.outlineVariant }

    OutlinedCard(Modifier.fillMaxWidth(), shape = MaterialTheme.shapes.large, border = BorderStroke(1.5.dp, border)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Chip(if (survey) "Quick check-in" else (LABELS[type] ?: "Question"))
                Spacer(Modifier.weight(1f))
                when (state?.correct) {
                    true -> Text("Correct", color = scheme.tertiary, style = MaterialTheme.typography.labelLarge)
                    false -> Text("Not yet", color = scheme.error, style = MaterialTheme.typography.labelLarge)
                    null -> if (locked && enabled) Icon(T.CalendarRepeat, contentDescription = "Waiting for feedback",
                        tint = scheme.onSurfaceVariant, modifier = Modifier.size(18.dp))
                }
            }
            Markdown(q.s("prompt"))
            val visual = q["visual"]
            val visualUrl = when (visual) { is JsonPrimitive -> visual.content; is JsonObject -> visual.s("url").ifBlank { visual.s("src") }; else -> "" }
            if (visualUrl.startsWith("/") || visualUrl.startsWith("http")) Markdown("![${(visual as? JsonObject)?.s("caption") ?: ""}]($visualUrl)")
            if (q.s("code").isNotBlank()) CodeBlock("", q.s("code"))

            when (type) {
                "single", "true_false" -> Column {
                    val opts = if (type == "true_false" && options.isEmpty()) listOf("True", "False") else options
                    opts.forEachIndexed { i, o ->
                        Row(
                            Modifier.fillMaxWidth().heightIn(min = TouchTarget)
                                .selectable(selected = single == i, enabled = !locked, role = Role.RadioButton) { single = i },
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            RadioButton(selected = single == i, onClick = null, enabled = !locked)
                            Spacer(Modifier.width(10.dp))
                            Text("${LETTERS.getOrElse(i) { ' ' }}  ", style = MaterialTheme.typography.labelLarge, color = scheme.onSurfaceVariant)
                            Markdown(o, Modifier.weight(1f))
                        }
                    }
                }
                "multi" -> Column {
                    options.forEachIndexed { i, o ->
                        val checked = i in multi
                        Row(
                            Modifier.fillMaxWidth().heightIn(min = TouchTarget)
                                .toggleable(value = checked, enabled = !locked, role = Role.Checkbox) { if (it) multi.add(i) else multi.remove(i) },
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Checkbox(checked = checked, onCheckedChange = null, enabled = !locked)
                            Spacer(Modifier.width(10.dp))
                            Markdown(o, Modifier.weight(1f))
                        }
                    }
                }
                "ordering" -> Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    order.forEachIndexed { pos, idx ->
                        Row(Modifier.fillMaxWidth().semantics { stateDescription = "Position ${pos + 1} of ${order.size}" },
                            verticalAlignment = Alignment.CenterVertically) {
                            Text("${pos + 1}.", style = MaterialTheme.typography.labelLarge, modifier = Modifier.width(28.dp))
                            Markdown(options.getOrElse(idx) { "" }, Modifier.weight(1f))
                            IconButton(onClick = { if (pos > 0) { val t = order[pos - 1]; order[pos - 1] = order[pos]; order[pos] = t } },
                                enabled = !locked && pos > 0) { Icon(T.ChevronUp, contentDescription = "Move up") }
                            IconButton(onClick = { if (pos < order.lastIndex) { val t = order[pos + 1]; order[pos + 1] = order[pos]; order[pos] = t } },
                                enabled = !locked && pos < order.lastIndex) { Icon(T.ChevronDown, contentDescription = "Move down") }
                        }
                    }
                }
                else -> OutlinedTextField(
                    value = if (locked && state?.response?.isNotBlank() == true) state.response else text,
                    onValueChange = { text = it }, enabled = !locked,
                    label = { Text(if (type == "numeric") "Your number" else "Your answer") },
                    minLines = if (type in listOf("descriptive", "code")) 4 else 1,
                    singleLine = type in listOf("numeric", "fill_blank"),
                    textStyle = if (type == "code") MaterialTheme.typography.bodyMedium.copy(fontFamily = FontFamily.Monospace) else MaterialTheme.typography.bodyLarge,
                    keyboardOptions = KeyboardOptions(keyboardType = if (type == "numeric") KeyboardType.Decimal else KeyboardType.Text),
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            if (!locked && !survey) {
                Text("How sure are you?", style = MaterialTheme.typography.labelMedium, color = scheme.onSurfaceVariant)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("low" to "Guessing", "medium" to "Fairly sure", "high" to "Certain").forEach { (id, label) ->
                        FilterChip(selected = conf == id, onClick = { conf = id }, label = { Text(label) }, modifier = Modifier.heightIn(min = TouchTarget))
                    }
                }
            }
            val hint = q.s("hint")
            if (hint.isNotBlank() && !locked) {
                if (hintOpen) Row { Icon(T.Bolt, null, tint = scheme.primary, modifier = Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Markdown(hint, Modifier.weight(1f)) }
                else TextButton(onClick = { hintOpen = true }, modifier = Modifier.heightIn(min = TouchTarget)) { Text("Show a hint") }
            }
            if (state?.expected?.isNotBlank() == true) Text("Expected: ${state.expected}", style = MaterialTheme.typography.bodyMedium)
            if (state?.explanation?.isNotBlank() == true) Markdown(state.explanation, color = scheme.onSurfaceVariant)
            if (state?.feedback?.isNotBlank() == true) Markdown(state.feedback, color = scheme.onSurfaceVariant)

            if (!locked) {
                Button(
                    onClick = {
                        val response: Any = when (type) {
                            "numeric" -> (value as String).replace(',', '.')
                            else -> value!!
                        }
                        val payload = jsonOf(
                            "response" to response,
                            "elapsed_ms" to (System.currentTimeMillis() - started),
                            "confidence" to conf.ifEmpty { null },
                            "hinted" to if (hintOpen) true else null,
                        ).let { o -> JsonObject(o.filterValues { it !is kotlinx.serialization.json.JsonNull }) }
                        sentLocally = true
                        onSubmit("[answer q=$qid] $payload")
                    },
                    enabled = ready,
                    modifier = Modifier.fillMaxWidth().heightIn(min = TouchTarget),
                ) { Text(if (!survey && conf.isEmpty() && value != null) "Pick how sure you are" else "Submit answer") }
            } else if (state?.answered == true || sentLocally) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(T.CircleCheck, null, tint = scheme.onSurfaceVariant, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(if (state?.correct != null || state?.feedback?.isNotBlank() == true) "Answered" else "Answer sent — waiting for feedback",
                        style = MaterialTheme.typography.labelMedium, color = scheme.onSurfaceVariant)
                }
            }
        }
    }
}

/** Builds [QuestionState]s from a session's `questions` map (GET /api/sessions/{id}). */
fun questionStates(questions: JsonObject): Map<String, QuestionState> = questions.mapValues { (_, v) ->
    val e = v.obj(); val att = e.o("attempt")
    val correct = att["correct"]?.let { (it as? JsonPrimitive)?.content?.toBooleanStrictOrNull() }
    QuestionState(
        answered = e.s("status") == "answered" || att.isNotEmpty(),
        response = att.s("response"),
        correct = correct,
        feedback = att.s("feedback"),
        expected = att.s("expected"),
        explanation = att.s("explanation"),
    )
}
