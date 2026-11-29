package com.namma.agent

import com.namma.agent.data.parsePairingLink
import com.namma.agent.ui.chat.parseAnswer
import com.namma.agent.ui.components.InlinePart
import com.namma.agent.ui.components.MdBlock
import com.namma.agent.ui.components.parseMarkdown
import com.namma.agent.ui.components.simpleTex
import com.namma.agent.ui.components.splitInlineMath
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ParsingTest {
    @Test fun currencyIsNotMaths() {
        val parts = splitInlineMath("It costs $5 and $10 today")
        assertTrue(parts.all { it is InlinePart.Text })
    }

    @Test fun inlineAndDisplayMaths() {
        val parts = splitInlineMath("Area is \$\\pi r^2\$ and \\(x+1\\), then \$\$a=b\$\$ done")
        val maths = parts.filterIsInstance<InlinePart.Math>()
        assertEquals(listOf("\\pi r^2", "x+1", "a=b"), maths.map { it.tex })
        assertEquals(listOf(false, false, true), maths.map { it.display })
    }

    @Test fun codeSpansKeepTheirDollars() {
        assertTrue(splitInlineMath("run `echo \$HOME and \$PATH` now").all { it is InlinePart.Text })
    }

    @Test fun simpleTexBecomesUnicode() {
        assertEquals("Net worth = Assets − Liabilities", simpleTex("\\text{Net worth} = \\text{Assets} - \\text{Liabilities}"))
        assertEquals("₹40,000 − ₹8,000 = ₹32,000", simpleTex("₹40{,}000 - ₹8{,}000 = ₹32{,}000"))
        assertEquals("x² + y²", simpleTex("x^2 + y^{2}"))
        assertEquals("a/b", simpleTex("\\frac{a}{b}"))
        assertEquals("(a+1)/2", simpleTex("\\frac{a+1}{2}"))
        assertEquals("α ≤ β", simpleTex("\\alpha \\le \\beta"))
        assertEquals("90°", simpleTex("90^\\circ"))
    }

    @Test fun hardTexIsLeftToKatex() {
        assertNull(simpleTex("\\sum_{i=1}^{n} x_i"))
        assertNull(simpleTex("\\begin{pmatrix}1&2\\end{pmatrix}"))
        assertNull(simpleTex("e^{i\\pi}"))
    }

    @Test fun displayBlocksAcrossLines() {
        val blocks = parseMarkdown("So:\n\n\$\$\\text{Net worth} = \\text{Assets}\n\$\$\n\nNext")
        assertEquals(MdBlock.Math("\\text{Net worth} = \\text{Assets}"), blocks[1])
        assertEquals(MdBlock.Math("x=1"), parseMarkdown("\$\$x=1\$\$")[0])
        assertEquals(MdBlock.Math("y"), parseMarkdown("\\[\ny\n\\]")[0])
    }

    @Test fun pairingLinks() {
        val web = parsePairingLink("http://192.168.1.5:8765/pair#code=ABCD2345")!!
        assertEquals("http://192.168.1.5:8765", web.url); assertEquals("ABCD2345", web.code)
        val deep = parsePairingLink("namma://pair?url=https%3A%2F%2Fagent.example.com&code=K7QM3XPD")!!
        assertEquals("https://agent.example.com", deep.url); assertEquals("K7QM3XPD", deep.code)
        assertEquals("https://a.example/sub", parsePairingLink("https://a.example/sub/pair?code=X1")!!.url)
        assertNull(parsePairingLink("https://example.com/"))
        assertNull(parsePairingLink("hello"))
    }

    @Test fun answers() {
        assertEquals("B" to "certain", parseAnswer("""{"response":1,"confidence":"high"}"""))
        assertEquals("A, C" to "", parseAnswer("""{"response":[0,2]}"""))
        assertEquals("2,500 is the income because he receives it" to "fairly sure",
            parseAnswer("""{"response":"2,500 is the income because he receives it","confidence":"medium"}"""))
        assertEquals("42" to "", parseAnswer("""{"response":"42"}"""))
    }
}
