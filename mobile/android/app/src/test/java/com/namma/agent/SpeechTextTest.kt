package com.namma.agent

import com.namma.agent.voice.SpeechText
import com.namma.agent.voice.StreamCutter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** What read-aloud actually says (owner, 2026-11-29: the old TTS read symbols, emoji and URLs). */
class SpeechTextTest {
    private fun say(md: String) = SpeechText.plain(md)

    @Test fun emojiAndSymbolsBecomeWords() {
        assertEquals("Saved, shopping.md is ready to tap Send.", say("✅ Saved, `shopping.md` is ready → tap **Send**."))
        assertEquals("It's about 24 degrees Celsius, for example in Mysuru.", say("It's ~24°C, e.g. in Mysuru."))
        assertEquals("Open 2023 to 2024, call 98450-12345.", say("Open 2023–2024, call 98450-12345."))
    }

    @Test fun linksReadTheirTextAndBareUrlsTheirSite() {
        assertEquals("Try MTR for breakfast.", say("Try [MTR](https://mavallitiffinrooms.com/) for breakfast."))
        assertEquals("Details: a link to example.com now", say("Details: https://www.example.com/page?x=1 now"))
        assertFalse(say("See https://www.example.com/a/b?c=d").contains("https"))
    }

    @Test fun blocksAreDescribedNotRecited() {
        assertEquals("Here's the fix. There's a code snippet on screen. Run it.", say("Here's the fix.\n\n```python\nprint('x')\n```\n\nRun it."))
        assertEquals("Pick one. There's a question for you on screen.", say("Pick one.\n\n```question\n{\"id\":\"q1\"}\n```"))
        assertEquals("Done.", say("Done.\n\n```replies\n[\"Yes\",\"No\"]\n```"))
        assertEquals("I drew a diagram on screen.", say("```mermaid\ngraph TD; A-->B\n```"))
    }

    @Test fun smallTablesAreReadRowByRowBigOnesSummarised() {
        val small = "| City | Population |\n|---|---|\n| Mysuru | 920,550 |\n| Mangaluru | 623,841 |"
        assertEquals("Mysuru: Population 920,550. Mangaluru: Population 623,841.", say(small))
        val big = "| A | B |\n|---|---|\n" + (1..9).joinToString("\n") { "| $it | x |" }
        assertEquals("There's a table on screen with 9 rows: A, B.", say(big))
    }

    @Test fun headingsAndListItemsAreSentences() {
        assertEquals("Plan. Milk. Coffee powder. Bananas.", say("## Plan\n- [ ] Milk\n- [ ] Coffee powder\n1. Bananas"))
    }

    @Test fun simpleMathsIsSpoken() {
        assertEquals("Area is pi r squared.", say("Area is \$\\pi r^2\$."))
        assertTrue(say("Then \$\$\\int_0^1 f(x)\\,dx\$\$ holds").contains("a formula"))
    }

    @Test fun sentencesSplitButNotAfterTitlesOrDecimals() {
        assertEquals(listOf("Dr. Rao paid ₹3.5 lakh.", "Then he left!", "Why?"), SpeechText.splitSentences("Dr. Rao paid ₹3.5 lakh. Then he left! Why?"))
    }

    @Test fun eachScriptGetsItsOwnVoice() {
        val parts = SpeechText.prepare("Here is the greeting.\n\nನಮಸ್ಕಾರ, ಹೇಗಿದ್ದೀರಾ?\n\nनमस्ते, आप कैसे हैं?")
        assertEquals(listOf(null, "kn", "hi"), parts.map { it.lang })
        assertEquals(null, SpeechText.scriptLanguage("Bengaluru is in Karnataka"))
        assertEquals("ta", SpeechText.scriptLanguage("வணக்கம், சென்னை"))
        assertEquals(null, SpeechText.scriptLanguage("வணக்கம் from Chennai today"))   // mostly English: the default voice
    }

    @Test fun longRepliesAreChunkedAtSentences() {
        val md = (1..30).joinToString(" ") { "Sentence number $it is here." }
        val parts = SpeechText.prepare(md)
        assertTrue(parts.size > 1)
        assertTrue(parts.all { it.text.length <= 320 && it.text.endsWith(".") })
    }

    @Test fun streamingReadsFinishedSentencesOnceAndWaitsForOpenBlocks() {
        val c = StreamCutter()
        assertEquals(emptyList<String>(), c.feed("Hello th", done = false).map { it.text })
        assertEquals(listOf("Hello there."), c.feed("Hello there. How", done = false).map { it.text })
        assertEquals(listOf("How are you?"), c.feed("Hello there. How are you?\n\n```py\nx = 1", done = false).map { it.text })
        // The code block is still open: nothing from it yet.
        assertEquals(emptyList<String>(), c.feed("Hello there. How are you?\n\n```py\nx = 1\n", done = false).map { it.text })
        assertEquals(listOf("There's a code snippet on screen. Bye."),
            c.feed("Hello there. How are you?\n\n```py\nx = 1\n```\n\nBye.", done = true).map { it.text })
    }

    @Test fun streamingNeverRepeatsWhenTheFinalTextChanges() {
        val c = StreamCutter()
        c.feed("Checking the web now. ", done = false)
        // The final reply dropped the progress note: nothing already read is read again.
        val rest = c.feed("Here are two places. Brahmin's Coffee Bar and MTR.", done = true).joinToString(" ") { it.text }
        assertFalse(rest.contains("Checking the web"))
    }
}
