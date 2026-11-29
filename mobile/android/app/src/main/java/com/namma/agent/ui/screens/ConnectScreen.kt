package com.namma.agent.ui.screens

import android.net.Uri
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import com.google.zxing.client.android.Intents
import com.namma.agent.data.parsePairingLink
import com.namma.agent.LocalApp
import com.namma.agent.PairRequest
import com.namma.agent.data.FoundAgent
import com.namma.agent.data.discoverAgents
import com.namma.agent.ui.chat.DeskButton
import com.namma.agent.ui.components.ChatBackdrop
import com.namma.agent.ui.components.ListRow
import com.namma.agent.ui.components.Medallion
import com.namma.agent.ui.components.RowGroup
import com.namma.agent.ui.components.SectionLabel
import com.namma.agent.ui.components.T
import com.namma.agent.ui.components.TouchTarget
import com.namma.agent.ui.theme.NammaTheme
import kotlinx.coroutines.launch

@Composable
fun ConnectScreen(prefill: PairRequest?, canCancel: Boolean, onDone: () -> Unit) {
    val app = LocalApp.current
    val t = NammaTheme.tokens
    val scope = rememberCoroutineScope()
    var url by rememberSaveable { mutableStateOf(prefill?.url.orEmpty()) }
    var code by rememberSaveable { mutableStateOf(prefill?.code.orEmpty()) }
    var deviceName by rememberSaveable { mutableStateOf(defaultDeviceName()) }
    var busy by rememberSaveable { mutableStateOf(false) }
    var error by rememberSaveable { mutableStateOf<String?>(null) }
    var found by remember { mutableStateOf<List<FoundAgent>>(emptyList()) }
    var scanning by remember { mutableStateOf(false) }

    fun link(open: Boolean = false) {
        if (busy) return
        busy = true; error = null
        scope.launch {
            val err = if (open) app.addOpen(url) else app.pair(url, code, deviceName.ifBlank { defaultDeviceName() })
            busy = false
            if (err == null) onDone() else error = err
        }
    }

    /** Look for agents on this Wi-Fi; with a code but no address, use the one we find. */
    fun discover(autoLink: Boolean = false) {
        scanning = true
        scope.launch {
            found = discoverAgents()
            scanning = false
            if (url.isBlank() && found.size == 1) {
                url = found[0].url
                if (autoLink && code.length >= 8) link()
            }
        }
    }

    val scanner = rememberLauncherForActivityResult(ScanContract()) { result ->
        val raw = result.contents ?: return@rememberLauncherForActivityResult
        val req = parsePairingLink(raw)
        when {
            req != null -> {
                if (req.url.isNotBlank()) url = req.url
                code = req.code
                if (url.isNotBlank() && code.isNotBlank()) link() else discover(autoLink = true)
            }
            raw.startsWith("http") -> url = raw.trim().trimEnd('/')
            else -> error = "That QR code isn't a Namma Agent pairing code."
        }
    }

    LaunchedEffect(prefill) {
        when {
            prefill != null && prefill.url.isNotBlank() && prefill.code.isNotBlank() -> link()
            else -> discover(autoLink = prefill != null)
        }
    }
    if (canCancel) BackHandler { onDone() }

    Box(Modifier.fillMaxSize()) {
        ChatBackdrop(mode = "setup", page = true)
        Column(
            Modifier.fillMaxSize().systemBarsPadding().imePadding().verticalScroll(rememberScrollState()).padding(horizontal = 24.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            if (canCancel) IconButton(onClick = onDone) { Icon(T.ArrowLeft, "Cancel") } else Spacer(Modifier.size(28.dp))
            Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) { Medallion(84.dp, solid = true) }
            Text("Connect to your agent", style = MaterialTheme.typography.headlineMedium, textAlign = TextAlign.Center,
                modifier = Modifier.fillMaxWidth().semantics { heading() })
            Text("Your agent runs on your computer or a server — even a free Oracle Cloud VM. Link this phone once and use everything from here.",
                style = MaterialTheme.typography.bodyLarge, color = t.fgMuted, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth())

            // No computer or server? The agent can run on the phone itself, with your model API key.
            Surface(
                onClick = { scope.launch { app.useDevice(); onDone() } }, shape = RoundedCornerShape(16.dp),
                color = t.accentWash.copy(alpha = 0.9f), border = BorderStroke(1.dp, t.accent.copy(alpha = 0.35f)),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(T.DeviceMobile, null, tint = t.accent)
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text("Run the agent on this phone", style = MaterialTheme.typography.titleSmall)
                        Text("No computer or server needed. It calls your model provider directly and uses phone tools: web, reminders, calendar, messages (you tap Send), files in its own folder.",
                            style = MaterialTheme.typography.bodySmall, color = t.fgMuted)
                    }
                    Icon(T.ChevronRight, null, tint = t.fgSubtle)
                }
            }
            SectionLabel("Or link to your computer or server", Modifier.padding(start = 0.dp))

            DeskButton("Scan pairing QR code", icon = T.Qrcode, modifier = Modifier.fillMaxWidth()) {
                scanner.launch(ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE).setPrompt("Scan the pairing QR from your agent")
                    .setBeepEnabled(false).setOrientationLocked(false)
                    // Terminals with a dark background draw the QR inverted (light on dark).
                    .addExtra(Intents.Scan.SCAN_TYPE, Intents.Scan.MIXED_SCAN))
            }

            SectionLabel("On this Wi-Fi", Modifier.padding(start = 0.dp))
            RowGroup(Modifier.padding(horizontal = 0.dp)) {
                when {
                    scanning -> Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                        CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp); Spacer(Modifier.width(10.dp)); Text("Looking for agents…", color = t.fgMuted)
                    }
                    found.isEmpty() -> ListRow("No agent found yet",
                        "On your computer: Settings → Devices → Allow phones on this Wi-Fi. Or run `namma serve --lan`.", T.Wifi,
                        trailing = { TextButton(onClick = { discover() }) { Text("Search") } }, maxSubtitleLines = 3)
                    else -> found.forEach { a ->
                        ListRow(a.name, a.url, T.Server, iconTint = if (url == a.url) t.success else t.accent,
                            onClick = { url = a.url }, trailing = { if (url == a.url) Icon(T.Check, "Selected", tint = t.success) })
                    }
                }
            }

            OutlinedTextField(
                value = url, onValueChange = { url = it.trim() }, label = { Text("Server address") },
                placeholder = { Text("192.168.1.20:8765 or https://agent.example.com") },
                leadingIcon = { Icon(T.Server, null) }, singleLine = true,
                supportingText = { Text("Testing in the Android emulator? Your computer is 10.0.2.2", color = t.fgSubtle) },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next, autoCorrectEnabled = false),
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = code, onValueChange = { v -> code = v.uppercase().filter { it.isLetterOrDigit() || it == '-' }.take(9) },
                label = { Text("Pairing code") }, placeholder = { Text("ABCD-2345") }, leadingIcon = { Icon(T.Key, null) }, singleLine = true,
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters, keyboardType = KeyboardType.Ascii,
                    imeAction = ImeAction.Next, autoCorrectEnabled = false),
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = deviceName, onValueChange = { deviceName = it.take(60) }, label = { Text("Name for this phone") },
                leadingIcon = { Icon(T.DeviceMobile, null) }, singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go), keyboardActions = KeyboardActions(onGo = { link() }),
                modifier = Modifier.fillMaxWidth(),
            )
            error?.let {
                Surface(color = t.danger.copy(alpha = 0.08f), shape = RoundedCornerShape(12.dp), border = BorderStroke(1.dp, t.danger.copy(alpha = 0.3f)),
                    modifier = Modifier.fillMaxWidth().semantics { liveRegion = LiveRegionMode.Assertive }) {
                    Text(it, color = t.fg, modifier = Modifier.padding(14.dp))
                }
            }
            DeskButton(if (busy) "Linking…" else "Link this phone", icon = T.Link, enabled = !busy && url.isNotBlank() && code.length >= 8,
                modifier = Modifier.fillMaxWidth()) { link() }
            TextButton(onClick = { link(open = true) }, enabled = !busy && url.isNotBlank(), modifier = Modifier.fillMaxWidth().heightIn(min = TouchTarget)) {
                Text("My agent has no password on this network — connect without a code")
            }
            Surface(color = t.surface.copy(alpha = 0.9f), shape = RoundedCornerShape(16.dp), border = BorderStroke(1.dp, t.border), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Where's my pairing code?", style = MaterialTheme.typography.titleSmall)
                    Bullet("Desktop app: Settings → Devices → Pair a phone or computer")
                    Bullet("Telegram: send /pair to your agent's bot")
                    Bullet("Server: run  namma devices pair")
                    Text("Codes work once and expire after 10 minutes. Each phone gets its own key you can revoke.",
                        style = MaterialTheme.typography.bodySmall, color = t.fgMuted)
                }
            }
            Spacer(Modifier.size(24.dp))
        }
    }
}

@Composable
private fun Bullet(text: String) {
    Row(verticalAlignment = Alignment.Top) {
        Text("•", color = NammaTheme.tokens.accent, modifier = Modifier.width(16.dp))
        Text(text, style = MaterialTheme.typography.bodyMedium)
    }
}

private fun defaultDeviceName(): String {
    val maker = Build.MANUFACTURER.replaceFirstChar { it.uppercase() }
    val model = Build.MODEL.orEmpty()
    return if (model.startsWith(maker, ignoreCase = true)) model else "$maker $model".trim()
}
