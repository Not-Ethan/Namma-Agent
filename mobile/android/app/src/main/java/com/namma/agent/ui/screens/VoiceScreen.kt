package com.namma.agent.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.namma.agent.LocalApp
import com.namma.agent.ui.Nav
import com.namma.agent.ui.chat.speedLabel
import com.namma.agent.ui.components.ListRow
import com.namma.agent.ui.components.RowGroup
import com.namma.agent.ui.components.SectionLabel
import com.namma.agent.ui.components.T
import com.namma.agent.ui.theme.NammaTheme
import com.namma.agent.voice.VoiceInfo
import com.namma.agent.voice.VoicePrefs
import kotlinx.coroutines.launch
import java.util.Locale

/** "en-in-x-ahp-local" → "Voice AHP"; other engines' names pass through. */
fun voiceTitle(v: VoiceInfo): String {
    val code = Regex("-x-([a-z0-9]+)-").find(v.name)?.groupValues?.get(1)
    return if (code != null) "Voice ${code.uppercase()}" else v.name
}

private val INDIAN = linkedMapOf("kn" to "Kannada", "hi" to "Hindi", "ta" to "Tamil", "te" to "Telugu", "ml" to "Malayalam",
    "bn" to "Bengali", "gu" to "Gujarati", "mr" to "Marathi", "pa" to "Punjabi")

/** Settings → Voice: how replies are read aloud on this phone (both agent modes). */
@Composable
fun VoiceSettings(nav: Nav) {
    val app = LocalApp.current
    val t = NammaTheme.tokens
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val tts = app.voice
    val prefs by app.store.voicePrefs.collectAsState(initial = VoicePrefs())
    val autoSpeak by app.store.autoSpeak.collectAsState(initial = false)
    var showAll by rememberSaveable { mutableStateOf(false) }
    var voices by remember { mutableStateOf<List<VoiceInfo>>(emptyList()) }
    LaunchedEffect(tts.ready) { voices = tts.voices() }
    var rate by remember(prefs.rate) { mutableFloatStateOf(prefs.rate) }
    var pitch by remember(prefs.pitch) { mutableFloatStateOf(prefs.pitch) }
    val sample = "Hi, I'm ${app.assistantName}. This is how I'll read your replies."
    val phoneLang = Locale.getDefault().language
    val shown = if (showAll) voices else voices.filter { it.locale.language == phoneLang }.take(12)

    SubScreen("Voice", nav, subtitle = "Reading replies aloud") {
        LazyColumn(contentPadding = PaddingValues(bottom = 40.dp)) {
            if (tts.failed) item {
                RowGroup {
                    ListRow("No text-to-speech engine", tts.error ?: "Install Google's Speech Services to hear replies.", T.AlertTriangle,
                        iconTint = t.danger, onClick = { runCatching { ctx.startActivity(tts.installVoicesIntent()) } })
                }
            }
            item { SectionLabel("Reading") }
            item {
                RowGroup {
                    ToggleRow("Read replies aloud", autoSpeak, "Starts with the first sentence while the reply is still being written") { v ->
                        scope.launch { app.store.setAutoSpeak(v) }
                    }
                    HorizontalDivider(Modifier.padding(start = 16.dp), color = t.borderSoft)
                    Column(Modifier.padding(horizontal = 16.dp, vertical = 10.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("Speed", style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
                            Text(speedLabel((rate * 20).toInt() / 20f), color = t.accent, style = MaterialTheme.typography.labelLarge)
                        }
                        Slider(value = rate, onValueChange = { rate = it }, valueRange = 0.5f..2.0f, steps = 29,
                            onValueChangeFinished = { scope.launch { app.store.setTtsRate((rate * 20).toInt() / 20f) } },
                            modifier = Modifier.semantics { contentDescription = "Reading speed" })
                    }
                    Column(Modifier.padding(horizontal = 16.dp, vertical = 6.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("Pitch", style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
                            Text(when { pitch < 0.95f -> "Lower"; pitch > 1.05f -> "Higher"; else -> "Natural" }, color = t.accent, style = MaterialTheme.typography.labelLarge)
                        }
                        Slider(value = pitch, onValueChange = { pitch = it }, valueRange = 0.7f..1.4f, steps = 13,
                            onValueChangeFinished = { scope.launch { app.store.setTtsPitch(pitch) } },
                            modifier = Modifier.semantics { contentDescription = "Voice pitch" })
                    }
                    HorizontalDivider(Modifier.padding(start = 16.dp), color = t.borderSoft)
                    val have = INDIAN.filterKeys { tts.hasLanguage(it) }.values
                    ToggleRow("Read each language in its own voice", prefs.nativeLanguages,
                        sub = if (have.isEmpty()) "Kannada, Hindi, Tamil… are read by a voice for that language once it's downloaded (below)."
                        else "Installed: ${have.joinToString()}. Other text uses your chosen voice.") { v ->
                        scope.launch { app.store.setTtsNativeLanguages(v) }
                    }
                    TextButtonRow("Hear it") { tts.preview(prefs.voice.ifBlank { voices.firstOrNull()?.name.orEmpty() }, sample) }
                }
            }
            item { SectionLabel("Voice") }
            item {
                RowGroup {
                    VoiceRow("Automatic", "The most natural voice installed for ${Locale.getDefault().displayLanguage}", selected = prefs.voice.isBlank(),
                        onPick = { scope.launch { app.store.setTtsVoice("") } }, onPlay = null)
                }
            }
            items(shown, key = { it.name }) { v ->
                RowGroup {
                    VoiceRow(voiceTitle(v), listOf(v.language, v.qualityLabel, if (v.needsNetwork) "needs internet" else "offline").joinToString(" · "),
                        selected = prefs.voice == v.name,
                        onPick = { scope.launch { app.store.setTtsVoice(v.name) } },
                        onPlay = { tts.preview(v.name, sample) })
                }
            }
            if (voices.isNotEmpty()) item {
                TextButton(onClick = { showAll = !showAll }, modifier = Modifier.padding(horizontal = 8.dp)) {
                    Text(if (showAll) "Only ${Locale.getDefault().displayLanguage}" else "Show voices for every language (${voices.size})")
                }
            }
            item { SectionLabel("More voices") }
            item {
                RowGroup {
                    ListRow("Download voices", "Add natural voices and Indian languages (Kannada, Hindi, Tamil…) for offline use", T.Download,
                        onClick = { runCatching { ctx.startActivity(tts.installVoicesIntent()) } })
                    ListRow("Android text-to-speech settings", "Choose the speech engine", T.Settings,
                        onClick = { runCatching { ctx.startActivity(tts.systemSettingsIntent()) } })
                }
            }
        }
    }
}

@Composable
private fun VoiceRow(title: String, sub: String, selected: Boolean, onPick: () -> Unit, onPlay: (() -> Unit)?) {
    val t = NammaTheme.tokens
    Row(
        Modifier.fillMaxWidth().heightIn(min = 60.dp).selectable(selected, role = Role.RadioButton, onClick = onPick).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected, null)
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(sub, style = MaterialTheme.typography.bodySmall, color = t.fgMuted)
        }
        if (onPlay != null) IconButton(onClick = onPlay) { Icon(T.PlayerPlay, "Hear $title", tint = t.accent) }
    }
}

@Composable
private fun TextButtonRow(label: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp)) {
        TextButton(onClick = onClick) { Icon(T.Volume, null); Spacer(Modifier.width(6.dp)); Text(label) }
    }
}
