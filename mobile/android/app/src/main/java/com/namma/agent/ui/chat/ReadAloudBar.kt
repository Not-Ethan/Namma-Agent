package com.namma.agent.ui.chat

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.namma.agent.ui.components.T
import com.namma.agent.ui.theme.NammaTheme

/** Speeds the chip cycles through. */
val READ_SPEEDS = listOf(1.0f, 1.25f, 1.5f, 1.75f, 2.0f, 0.75f)

fun speedLabel(r: Float): String = (if (r % 1f == 0f) "%.0f" else if ((r * 10) % 1f == 0f) "%.1f" else "%.2f").format(r) + "×"

/**
 * The read-aloud player above the composer: progress through the reply,
 * back / pause–resume / forward, speed, stop.
 */
@Composable
fun ReadAloudBar(
    index: Int, total: Int, paused: Boolean, rate: Float,
    onPause: () -> Unit, onResume: () -> Unit, onSkip: (Int) -> Unit, onStop: () -> Unit, onRate: (Float) -> Unit,
) {
    val t = NammaTheme.tokens
    Surface(
        color = t.surfaceRaised.copy(alpha = 0.95f), border = BorderStroke(1.dp, t.border), shape = RoundedCornerShape(12.dp),
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp),
    ) {
        Column {
            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).padding(start = 12.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(T.Volume, null, Modifier.size(16.dp), tint = t.accent)
                Spacer(Modifier.width(8.dp))
                Text(
                    if (paused) "Paused" else if (total > 1) "Reading ${minOf(index + 1, total)}/$total" else "Reading aloud",
                    style = MaterialTheme.typography.labelLarge, maxLines = 1, modifier = Modifier.weight(1f)
                        .semantics { liveRegion = LiveRegionMode.Polite },
                )
                IconButton(onClick = { onSkip(-1) }, enabled = index > 0) { Icon(T.ChevronLeft, "Previous part") }
                IconButton(onClick = { if (paused) onResume() else onPause() }) {
                    Icon(if (paused) T.PlayerPlay else T.PlayerPause, if (paused) "Resume reading" else "Pause reading")
                }
                IconButton(onClick = { onSkip(1) }, enabled = index < total - 1) { Icon(T.ChevronRight, "Next part") }
                TextButton(onClick = { onRate(READ_SPEEDS[(READ_SPEEDS.indexOf(rate).takeIf { it >= 0 } ?: 0).let { (it + 1) % READ_SPEEDS.size }]) },
                    modifier = Modifier.semantics { contentDescription = "Reading speed ${speedLabel(rate)}, tap to change" }) {
                    Text(speedLabel(rate), style = MaterialTheme.typography.labelLarge, color = t.accent)
                }
                IconButton(onClick = onStop) { Icon(T.PlayerStop, "Stop reading") }
            }
            if (total > 1) LinearProgressIndicator(
                progress = { (index + 1f) / total }, strokeCap = StrokeCap.Round,
                modifier = Modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, bottom = 8.dp).heightIn(max = 3.dp),
                color = t.accent, trackColor = t.borderSoft,
            )
        }
    }
}
