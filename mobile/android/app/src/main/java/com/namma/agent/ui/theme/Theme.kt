package com.namma.agent.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.namma.agent.R

/**
 * The desktop app's design tokens (namma_agent/webui/src/index.css), one to
 * one: the same five themes, the same paper / ink / brand values, light and
 * dark. Screens read [NammaTheme.tokens] for anything Material doesn't name
 * (logo ink, coin face, the mode paints of the chat background).
 */
@Immutable
data class Tokens(
    val dark: Boolean,
    val bg: Color,
    val surface: Color,
    val surfaceRaised: Color,
    val surfaceSunken: Color,
    val surfaceHover: Color,
    val fg: Color,
    val fgMuted: Color,
    val fgSubtle: Color,
    val border: Color,
    val borderSoft: Color,
    val accent: Color,
    val accentFg: Color,
    val accentWash: Color,
    val accentSoft: Color,
    val accentDeep: Color,
    val accentBright: Color,
    val danger: Color,
    val warning: Color,
    val success: Color,
    val logoInk: Color,
    val coinFace: Color,
    val coinInk: Color,
    val ink: Color,              // the line art's ink (chat background)
    val serifIsCinzel: Boolean,
) {
    /** Paint of the chat background for a conversation mode (agent / chat / setup). */
    fun modePaint(mode: String): Color = when (mode) {
        "chat" -> if (dark) rgb(248, 128, 100) else rgb(194, 84, 64)     // Scriba: terracotta
        "setup" -> if (dark) rgb(45, 212, 191) else rgb(13, 148, 136)   // Architectus: teal
        else -> if (dark) rgb(251, 191, 36) else rgb(202, 138, 4)       // Imperator: gold
    }
    val paintA: Color get() = if (dark) accentBright else accent
}

private fun rgb(r: Int, g: Int, b: Int) = Color(r, g, b)

/** A desktop theme's raw palette (light surfaces + night surfaces). */
data class Palette(
    val id: String, val label: String,
    val paper: Color, val paperSoft: Color, val paperPanel: Color, val paperSink: Color,
    val ink: Color, val inkSoft: Color, val inkFaint: Color, val line: Color, val lineSoft: Color,
    val brand: Color, val brandSoft: Color, val brandDeep: Color, val brandWash: Color, val accentBright: Color,
    val night: Color, val nightSoft: Color, val nightPanel: Color, val nightLine: Color, val nightInk: Color, val nightFaint: Color,
    val darkBrand: Color? = null, val darkBrandDeep: Color? = null,
)

val Palettes = listOf(
    Palette("default", "Default",
        rgb(246, 248, 252), rgb(238, 241, 247), rgb(255, 255, 255), rgb(233, 237, 245),
        rgb(16, 19, 26), rgb(90, 96, 110), rgb(104, 110, 123), rgb(230, 233, 240), rgb(239, 241, 246),
        rgb(47, 107, 255), rgb(231, 238, 255), rgb(31, 79, 214), rgb(241, 245, 255), rgb(111, 155, 255),
        rgb(13, 16, 23), rgb(20, 25, 37), rgb(26, 32, 48), rgb(40, 48, 63), rgb(231, 236, 245), rgb(152, 161, 179)),
    Palette("slate", "Slate",
        rgb(244, 246, 249), rgb(233, 237, 242), rgb(255, 255, 255), rgb(226, 231, 238),
        rgb(27, 34, 48), rgb(92, 102, 120), rgb(98, 108, 125), rgb(221, 227, 234), rgb(234, 238, 243),
        rgb(61, 96, 148), rgb(228, 235, 243), rgb(45, 74, 120), rgb(238, 243, 248), rgb(138, 168, 211),
        rgb(17, 22, 30), rgb(26, 33, 44), rgb(33, 42, 56), rgb(48, 58, 75), rgb(221, 228, 238), rgb(139, 151, 168)),
    Palette("classic", "Classic",
        rgb(250, 249, 245), rgb(243, 241, 234), rgb(255, 255, 255), rgb(239, 236, 227),
        rgb(45, 42, 38), rgb(107, 103, 96), rgb(114, 109, 99), rgb(232, 228, 217), rgb(240, 237, 228),
        rgb(204, 120, 92), rgb(224, 168, 144), rgb(184, 98, 63), rgb(246, 236, 230), rgb(224, 168, 144),
        rgb(38, 38, 36), rgb(48, 48, 46), rgb(47, 47, 45), rgb(61, 61, 58), rgb(236, 233, 226), rgb(168, 163, 154)),
    Palette("mono", "Mono",
        rgb(250, 250, 250), rgb(242, 242, 242), rgb(255, 255, 255), rgb(235, 235, 235),
        rgb(23, 23, 23), rgb(92, 92, 92), rgb(110, 110, 110), rgb(228, 228, 228), rgb(239, 239, 239),
        rgb(63, 63, 70), rgb(231, 231, 234), rgb(24, 24, 27), rgb(244, 244, 245), rgb(161, 161, 170),
        rgb(18, 18, 18), rgb(31, 31, 31), rgb(38, 38, 38), rgb(56, 56, 56), rgb(237, 237, 237), rgb(150, 150, 150),
        darkBrand = rgb(82, 82, 91), darkBrandDeep = rgb(113, 113, 122)),
    Palette("imperium", "Imperium",
        rgb(248, 244, 236), rgb(240, 234, 222), rgb(255, 252, 246), rgb(233, 225, 211),
        rgb(38, 26, 24), rgb(98, 80, 72), rgb(110, 92, 82), rgb(228, 218, 202), rgb(238, 231, 219),
        rgb(122, 30, 78), rgb(238, 220, 230), rgb(94, 20, 60), rgb(247, 237, 241), rgb(222, 140, 186),
        rgb(22, 14, 18), rgb(33, 22, 28), rgb(44, 30, 37), rgb(64, 46, 54), rgb(242, 233, 224), rgb(178, 160, 152),
        darkBrand = rgb(150, 48, 102), darkBrandDeep = rgb(176, 64, 124)),
)

fun tokensFor(p: Palette, dark: Boolean): Tokens = if (!dark) Tokens(
    dark = false, bg = p.paper, surface = p.paperPanel, surfaceRaised = p.paperPanel, surfaceSunken = p.paperSoft,
    surfaceHover = p.paperSoft, fg = p.ink, fgMuted = p.inkSoft, fgSubtle = p.inkFaint, border = p.line, borderSoft = p.lineSoft,
    accent = p.brand, accentFg = Color.White, accentWash = p.brandWash, accentSoft = p.brandSoft, accentDeep = p.brandDeep,
    accentBright = p.accentBright, danger = rgb(200, 30, 30), warning = rgb(161, 98, 7), success = rgb(4, 120, 87),
    logoInk = rgb(44, 56, 104), coinFace = p.paperPanel, coinInk = rgb(44, 56, 104), ink = p.ink,
    serifIsCinzel = p.id == "imperium",
) else Tokens(
    dark = true, bg = p.night, surface = p.nightSoft, surfaceRaised = p.nightPanel, surfaceSunken = p.night,
    surfaceHover = p.nightSoft, fg = p.nightInk, fgMuted = p.nightFaint, fgSubtle = p.nightFaint, border = p.nightLine,
    borderSoft = p.nightLine.copy(alpha = 0.6f),
    accent = p.darkBrand ?: p.brand, accentFg = Color.White, accentWash = p.nightSoft, accentSoft = p.nightPanel,
    accentDeep = p.darkBrandDeep ?: p.brandDeep, accentBright = p.accentBright,
    danger = rgb(248, 113, 113), warning = rgb(251, 191, 36), success = rgb(52, 211, 153),
    logoInk = rgb(178, 192, 238), coinFace = rgb(247, 245, 239), coinInk = rgb(28, 31, 46), ink = p.nightInk,
    serifIsCinzel = p.id == "imperium",
)

private fun schemeFor(t: Tokens): ColorScheme = if (!t.dark) lightColorScheme(
    primary = t.accent, onPrimary = t.accentFg, primaryContainer = t.accentWash, onPrimaryContainer = t.accentDeep,
    secondary = t.accentDeep, onSecondary = Color.White, secondaryContainer = t.surfaceSunken, onSecondaryContainer = t.fg,
    tertiary = t.success, onTertiary = Color.White, tertiaryContainer = t.accentWash, onTertiaryContainer = t.fg,
    background = t.bg, onBackground = t.fg, surface = t.bg, onSurface = t.fg,
    surfaceVariant = t.surfaceSunken, onSurfaceVariant = t.fgMuted,
    surfaceContainerLowest = t.surface, surfaceContainerLow = t.surface, surfaceContainer = t.surfaceSunken,
    surfaceContainerHigh = t.surfaceSunken, surfaceContainerHighest = t.surfaceHover,
    outline = t.fgSubtle.copy(alpha = 0.6f), outlineVariant = t.border,
    error = t.danger, onError = Color.White, errorContainer = Color(0xFFFDECEC), onErrorContainer = Color(0xFF7F1D1D),
    inverseSurface = t.fg, inverseOnSurface = t.bg, inversePrimary = t.accentBright,
) else darkColorScheme(
    primary = t.accent, onPrimary = t.accentFg, primaryContainer = t.surfaceRaised, onPrimaryContainer = t.fg,
    secondary = t.accentBright, onSecondary = t.bg, secondaryContainer = t.surfaceRaised, onSecondaryContainer = t.fg,
    tertiary = t.success, onTertiary = t.bg, tertiaryContainer = t.surfaceRaised, onTertiaryContainer = t.fg,
    background = t.bg, onBackground = t.fg, surface = t.bg, onSurface = t.fg,
    surfaceVariant = t.surface, onSurfaceVariant = t.fgMuted,
    surfaceContainerLowest = t.surface, surfaceContainerLow = t.surface, surfaceContainer = t.surfaceRaised,
    surfaceContainerHigh = t.surfaceRaised, surfaceContainerHighest = t.surfaceRaised,
    outline = t.fgSubtle.copy(alpha = 0.7f), outlineVariant = t.border,
    error = t.danger, onError = t.bg, errorContainer = Color(0xFF3B1414), onErrorContainer = Color(0xFFFECACA),
    inverseSurface = t.fg, inverseOnSurface = t.bg, inversePrimary = t.accent,
)

// ── Type: the desktop's stacks. Body = the platform's UI font (Segoe UI on
// Windows, Roboto/Google Sans here); headings = Georgia's open twin Gelasio, or
// Cinzel in the Imperium theme; code = JetBrains Mono. ───────────────────────

private fun variable(id: Int, w: Int) = Font(id, FontWeight(w), variationSettings = FontVariation.Settings(FontVariation.weight(w)))

val Gelasio = FontFamily(variable(R.font.gelasio, 400), variable(R.font.gelasio, 500), variable(R.font.gelasio, 600), variable(R.font.gelasio, 700))
val Cinzel = FontFamily(variable(R.font.cinzel, 400), variable(R.font.cinzel, 600), variable(R.font.cinzel, 700))
val JetBrainsMono = FontFamily(variable(R.font.jetbrains_mono, 400), variable(R.font.jetbrains_mono, 600))

// Ligatures off: code must show what was typed (`-->` stays three characters, not an arrow).
val MonoStyle = TextStyle(fontFamily = JetBrainsMono, fontSize = 13.sp, lineHeight = 19.sp, fontFeatureSettings = "liga 0, calt 0")

private fun typographyFor(serif: FontFamily, cinzel: Boolean): Typography {
    val b = Typography()
    val ls = if (cinzel) 0.4.sp else (-0.2).sp
    fun h(s: TextStyle, w: FontWeight = FontWeight.SemiBold) = s.copy(fontFamily = serif, fontWeight = w, letterSpacing = ls)
    return Typography(
        displayLarge = h(b.displayLarge), displayMedium = h(b.displayMedium), displaySmall = h(b.displaySmall),
        headlineLarge = h(b.headlineLarge), headlineMedium = h(b.headlineMedium.copy(fontSize = 26.sp)),
        headlineSmall = h(b.headlineSmall.copy(fontSize = 22.sp)),
        titleLarge = h(b.titleLarge.copy(fontSize = 20.sp)),
        titleMedium = b.titleMedium.copy(fontWeight = FontWeight.SemiBold, fontSize = 15.sp),
        titleSmall = b.titleSmall.copy(fontWeight = FontWeight.SemiBold),
        bodyLarge = b.bodyLarge.copy(fontSize = 15.sp, lineHeight = 23.sp),
        bodyMedium = b.bodyMedium.copy(fontSize = 14.sp, lineHeight = 20.sp),
        bodySmall = b.bodySmall.copy(fontSize = 12.5.sp, lineHeight = 17.sp),
        labelLarge = b.labelLarge.copy(fontWeight = FontWeight.SemiBold, fontSize = 14.sp),
        labelMedium = b.labelMedium.copy(fontSize = 12.sp, fontWeight = FontWeight.Medium),
        labelSmall = b.labelSmall.copy(fontSize = 11.sp),
    )
}

// Desktop radii: rounded-lg 8, rounded-xl 12, rounded-2xl 16, cards 20.
val AppShapes = Shapes(
    extraSmall = RoundedCornerShape(6.dp),
    small = RoundedCornerShape(8.dp),
    medium = RoundedCornerShape(12.dp),
    large = RoundedCornerShape(16.dp),
    extraLarge = RoundedCornerShape(22.dp),
)

val LocalTokens = staticCompositionLocalOf { tokensFor(Palettes[0], false) }

object NammaTheme {
    val tokens: Tokens @Composable get() = LocalTokens.current
}

/** Old settings stored "dynamic" / "clay"; map them onto the desktop themes. */
fun normalizeThemeId(id: String): String = when (id) {
    "clay" -> "classic"
    "dynamic", "" -> "default"
    else -> if (Palettes.any { it.id == id }) id else "default"
}

@Composable
fun NammaTheme(themeId: String = "default", darkMode: String = "system", content: @Composable () -> Unit) {
    val dark = when (darkMode) { "dark" -> true; "light" -> false; else -> isSystemInDarkTheme() }
    val palette = Palettes.firstOrNull { it.id == normalizeThemeId(themeId) } ?: Palettes[0]
    val tokens = tokensFor(palette, dark)
    val serif = if (tokens.serifIsCinzel) Cinzel else Gelasio
    CompositionLocalProvider(LocalTokens provides tokens) {
        MaterialTheme(colorScheme = schemeFor(tokens), typography = typographyFor(serif, tokens.serifIsCinzel), shapes = AppShapes) {
            // Text outside a Surface (the connect screen, dialogs' custom content)
            // would otherwise default to black — unreadable in dark mode.
            CompositionLocalProvider(LocalContentColor provides tokens.fg, content = content)
        }
    }
}
