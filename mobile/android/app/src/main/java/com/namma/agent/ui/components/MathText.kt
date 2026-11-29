package com.namma.agent.ui.components

/**
 * Maths in chat text, split out the way the web UI's remark-math does it.
 *
 *  - `$…$` and `\(…\)` are inline; `$$…$$` and `\[…\]` are display.
 *  - A `$` only opens maths when a non-space follows it, and only closes when a
 *    non-space precedes it and no digit follows (so "costs $5 and $10" stays text).
 *  - `\$` is a literal dollar; nothing inside `inline code` is maths.
 */
sealed interface InlinePart {
    data class Text(val text: String) : InlinePart
    data class Math(val tex: String, val display: Boolean = false) : InlinePart
}

fun splitInlineMath(text: String): List<InlinePart> {
    val out = mutableListOf<InlinePart>()
    val buf = StringBuilder()
    fun flushText() { if (buf.isNotEmpty()) { out += InlinePart.Text(buf.toString()); buf.clear() } }
    var i = 0
    val n = text.length
    while (i < n) {
        val c = text[i]
        when {
            c == '`' -> {                                   // copy a code span verbatim
                val end = text.indexOf('`', i + 1)
                if (end < 0) { buf.append(text, i, n); i = n } else { buf.append(text, i, end + 1); i = end + 1 }
            }
            c == '\\' && i + 1 < n && text[i + 1] == '$' -> { buf.append('\\').append('$'); i += 2 }
            c == '\\' && i + 1 < n && (text[i + 1] == '(' || text[i + 1] == '[') -> {
                val close = if (text[i + 1] == '(') "\\)" else "\\]"
                val end = text.indexOf(close, i + 2)
                if (end < 0) { buf.append(c); i++ } else {
                    flushText(); out += InlinePart.Math(text.substring(i + 2, end).trim(), display = text[i + 1] == '['); i = end + 2
                }
            }
            c == '$' && i + 1 < n && text[i + 1] == '$' -> {
                val end = text.indexOf("$$", i + 2)
                if (end < 0 || end == i + 2) { buf.append("$$"); i += 2 } else {
                    flushText(); out += InlinePart.Math(text.substring(i + 2, end).trim(), display = true); i = end + 2
                }
            }
            c == '$' && i + 1 < n && !text[i + 1].isWhitespace() -> {
                var j = i + 1
                var end = -1
                while (j < n) {
                    val ch = text[j]
                    if (ch == '\n' && j + 1 < n && text[j + 1] == '\n') break      // never across paragraphs
                    if (ch == '\\') { j += 2; continue }
                    if (ch == '$' && !text[j - 1].isWhitespace() && (j + 1 >= n || !text[j + 1].isDigit())) { end = j; break }
                    j++
                }
                if (end < 0) { buf.append(c); i++ } else {
                    flushText(); out += InlinePart.Math(text.substring(i + 1, end)); i = end + 1
                }
            }
            else -> { buf.append(c); i++ }
        }
    }
    flushText()
    return out
}

fun hasMath(text: String): Boolean =
    (text.contains('$') || text.contains("\\(") || text.contains("\\[")) && splitInlineMath(text).any { it is InlinePart.Math }

// ── A native fast path for simple expressions ───────────────────────────────

private val SYMBOLS = mapOf(
    "times" to "×", "cdot" to "·", "div" to "÷", "pm" to "±", "mp" to "∓", "le" to "≤", "leq" to "≤", "ge" to "≥",
    "geq" to "≥", "ne" to "≠", "neq" to "≠", "approx" to "≈", "sim" to "∼", "equiv" to "≡", "to" to "→",
    "rightarrow" to "→", "leftarrow" to "←", "Rightarrow" to "⇒", "implies" to "⇒", "iff" to "⇔", "infty" to "∞",
    "partial" to "∂", "nabla" to "∇", "in" to "∈", "notin" to "∉", "subset" to "⊂", "cup" to "∪", "cap" to "∩",
    "forall" to "∀", "exists" to "∃", "neg" to "¬", "land" to "∧", "lor" to "∨", "ldots" to "…", "dots" to "…",
    "cdots" to "⋯", "degree" to "°", "circ" to "∘", "prime" to "′", "%" to "%", "$" to "$", "&" to "&", "#" to "#",
    "_" to "_", "{" to "{", "}" to "}", "," to " ", ";" to " ", ":" to " ", "!" to "", " " to " ", "quad" to "  ",
    "qquad" to "    ", "alpha" to "α", "beta" to "β", "gamma" to "γ", "delta" to "δ", "epsilon" to "ε",
    "varepsilon" to "ε", "zeta" to "ζ", "eta" to "η", "theta" to "θ", "iota" to "ι", "kappa" to "κ",
    "lambda" to "λ", "mu" to "μ", "nu" to "ν", "xi" to "ξ", "pi" to "π", "rho" to "ρ", "sigma" to "σ", "tau" to "τ",
    "phi" to "φ", "varphi" to "φ", "chi" to "χ", "psi" to "ψ", "omega" to "ω", "Gamma" to "Γ", "Delta" to "Δ",
    "Theta" to "Θ", "Lambda" to "Λ", "Pi" to "Π", "Sigma" to "Σ", "Phi" to "Φ", "Psi" to "Ψ", "Omega" to "Ω",
    "left" to "", "right" to "", "displaystyle" to "", "rupee" to "₹",
)
private val TEXT_CMDS = setOf("text", "mathrm", "textrm", "mathit", "textit", "mathbf", "textbf", "operatorname", "mbox")
private const val SUP_FROM = "0123456789+-=()ni"
private const val SUP_TO = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ"
private const val SUB_FROM = "0123456789+-=()aeoxijkmnt"
private const val SUB_TO = "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓᵢⱼₖₘₙₜ"

/**
 * Plain Unicode for simple TeX (`x^2`, `\frac{a}{b}`, `\text{Net worth}`, Greek,
 * relations), or null when the expression needs real typesetting (then KaTeX
 * draws it). Keeps short inline maths native: no WebView per paragraph.
 */
fun simpleTex(tex: String): String? {
    val p = TexReader(tex.trim())
    val s = p.expr(stopAt = null) ?: return null
    return if (p.done()) s.replace(Regex(" {2,}"), " ").trim() else null
}

private class TexReader(val s: String) {
    var i = 0
    fun done() = i >= s.length

    fun expr(stopAt: Char?): String? {
        val out = StringBuilder()
        while (i < s.length) {
            val c = s[i]
            if (stopAt != null && c == stopAt) return out.toString()
            when (c) {
                '{' -> { i++; val inner = expr('}') ?: return null; if (i >= s.length) return null; i++; out.append(if (inner == ",") "," else inner) }
                '}' -> return null
                '^', '_' -> {
                    i++
                    val arg = atom() ?: return null
                    val map = if (c == '^') SUP_FROM to SUP_TO else SUB_FROM to SUB_TO
                    if (c == '^' && (arg == "∘" || arg == "\\circ")) { out.append('°'); continue }
                    val conv = arg.map { ch -> map.first.indexOf(ch).takeIf { it >= 0 }?.let { map.second[it] } }
                    if (conv.any { it == null }) return null
                    out.append(conv.joinToString(""))
                }
                '\\' -> {
                    i++
                    if (i >= s.length) return null
                    val name = if (s[i].isLetter()) { val st = i; while (i < s.length && s[i].isLetter()) i++; s.substring(st, i) } else s[i++].toString()
                    when {
                        name in TEXT_CMDS -> { skipSpaces(); if (i >= s.length || s[i] != '{') return null; val st = ++i; val end = s.indexOf('}', st); if (end < 0) return null; out.append(s, st, end); i = end + 1 }
                        name == "frac" || name == "dfrac" || name == "tfrac" -> {
                            val a = atom() ?: return null; val b = atom() ?: return null
                            fun wrap(x: String) = if (x.length > 1 && x.any { !it.isLetterOrDigit() && it != '.' && it != ',' }) "($x)" else x
                            out.append(wrap(a)).append('/').append(wrap(b))
                        }
                        name == "sqrt" -> { val a = atom() ?: return null; out.append('√').append(if (a.length > 1) "($a)" else a) }
                        name in SYMBOLS -> out.append(SYMBOLS[name])
                        else -> return null
                    }
                }
                '&' -> return null
                else -> { out.append(if (c == '-') '−' else if (c == '*') '×' else c); i++ }
            }
        }
        return if (stopAt == null) out.toString() else null
    }

    /** One argument: a {group}, a \command, or a single character. */
    fun atom(): String? {
        skipSpaces()
        if (i >= s.length) return null
        return when (s[i]) {
            '{' -> { i++; val inner = expr('}') ?: return null; if (i >= s.length) return null; i++; inner }
            '\\' -> {
                val st = i; i++
                val name = if (i < s.length && s[i].isLetter()) { val a = i; while (i < s.length && s[i].isLetter()) i++; s.substring(a, i) } else if (i < s.length) s[i++].toString() else return null
                SYMBOLS[name] ?: run { i = st; null }
            }
            else -> s[i++].toString()
        }
    }

    fun skipSpaces() { while (i < s.length && s[i] == ' ') i++ }
}
