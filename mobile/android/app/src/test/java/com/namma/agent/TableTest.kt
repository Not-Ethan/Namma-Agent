package com.namma.agent

import android.graphics.Bitmap
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.unit.dp
import com.namma.agent.ui.components.Markdown
import com.namma.agent.ui.theme.NammaTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/** Owner report 2026-11-29: table columns didn't line up and stripes stopped short. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w411dp-h891dp-xxhdpi", application = android.app.Application::class)
class TableTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()

    private val md = """
| Problem | What it looks like | Typical fix |
|---|---|---|
| Bad chunking | The right fact is split across chunks | Split by headings/meaning; add overlap |
| Weak retrieval | Relevant document is not returned | Better embeddings, hybrid search, metadata filters |
| Too little context | Answer lacks needed details | Increase top-${'$'}k${'$'} or use reranking |
| Stale index | Answer cites an old policy | Re-index changed documents |

| Step | Done |
|---|---|
| Score | yes |
""".trimIndent()

    @Test fun columnsLineUpAndMathsRenders() {
        rule.setContent { NammaTheme { Surface { Column(Modifier.padding(16.dp)) { Markdown(md) } } } }
        rule.waitForIdle()
        // Every cell in a column starts at the same x.
        val lefts = listOf("Problem", "Bad chunking", "Weak retrieval", "Too little context", "Stale index").map { text ->
            rule.onAllNodesWithText(text).fetchSemanticsNodes().first().boundsInRoot.left
        }
        assertEquals(1, lefts.distinct().size)
        val second = listOf("What it looks like", "The right fact is split across chunks", "Answer cites an old policy").map { text ->
            rule.onAllNodesWithText(text).fetchSemanticsNodes().first().boundsInRoot.left
        }
        assertEquals(1, second.distinct().size)
        // ${'$'}k${'$'} is shown as maths, not with its dollars.
        assertEquals(1, rule.onAllNodesWithText("Increase top-k or use reranking").fetchSemanticsNodes().size)
        var bmp: Bitmap? = null
        rule.runOnUiThread {
            val v = rule.activity.window.decorView
            bmp = Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888).also { v.draw(android.graphics.Canvas(it)) }
        }
        File("build/screenshots").mkdirs()
        File("build/screenshots/13_table.png").outputStream().use { bmp!!.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }
}
