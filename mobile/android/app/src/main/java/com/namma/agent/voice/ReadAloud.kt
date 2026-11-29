package com.namma.agent.voice

import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.Locale

/** A voice the phone offers, for the Voice settings list. */
data class VoiceInfo(
    val name: String, val locale: Locale, val quality: Int, val needsNetwork: Boolean, val installed: Boolean,
) {
    val language: String get() = locale.getDisplayName(Locale.getDefault())
    val qualityLabel: String get() = when {
        quality >= Voice.QUALITY_VERY_HIGH -> "Natural"
        quality >= Voice.QUALITY_HIGH -> "High quality"
        else -> "Standard"
    }
}

/** What the user picked in Settings → Voice (kept in DataStore). */
data class VoicePrefs(
    val voice: String = "",          // "" = the best voice for the phone's language
    val rate: Float = 1.0f,
    val pitch: Float = 1.0f,
    val nativeLanguages: Boolean = true,
)

/**
 * Read-aloud for the whole app — one Android TextToSpeech engine, kept warm.
 *
 * Better than the first version (owner, 2026-11-29: "not feeling good with the tts"):
 * - the best installed voice for the language is chosen (natural/high quality, offline first),
 *   or the one picked in Settings → Voice, at the chosen speed and pitch;
 * - Kannada, Hindi, Tamil, Telugu… parts are read by a voice for that language;
 * - text is prepared for listening ([SpeechText]) instead of reading Markdown symbols;
 * - replies can be read while they stream, starting with the first sentence;
 * - pause / resume / skip and progress; speed changes apply at once;
 * - other audio is lowered while it speaks, and a call or another app taking
 *   audio pauses it;
 * - requests made before the engine is ready wait instead of being dropped.
 */
class ReadAloud(context: Context, private val prefsSource: () -> VoicePrefs = { VoicePrefs() }) {
    private val app = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val audio = app.getSystemService(AudioManager::class.java)

    var speakingId by mutableStateOf<String?>(null)
        private set
    var paused by mutableStateOf(false)
        private set
    /** Index of the part being read, and how many parts there are (grows while a reply streams). */
    var index by mutableIntStateOf(0)
        private set
    var total by mutableIntStateOf(0)
        private set
    var error by mutableStateOf<String?>(null)
    var ready by mutableStateOf(false)
        private set
    var failed by mutableStateOf(false)
        private set

    private var parts = mutableListOf<SpeechPart>()
    private var session = 0
    private var streamCutter: StreamCutter? = null
    private var streamDone = true
    private var queuedUpTo = 0           // parts handed to the engine in this run
    private val pending = mutableListOf<() -> Unit>()
    private var focus: AudioFocusRequest? = null

    private val attributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()

    private val tts: TextToSpeech = TextToSpeech(app) { status ->
        main.post {
            ready = status == TextToSpeech.SUCCESS
            failed = !ready
            if (ready) {
                tts.setAudioAttributes(attributes)
                pending.toList().forEach { it() }
            } else error = "This phone has no working text-to-speech engine. Install Google's Speech Services from the Play Store."
            pending.clear()
        }
    }

    init {
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) = main.post { onPart(utteranceId, started = true) }.let { }
            override fun onDone(utteranceId: String?) = main.post { onPart(utteranceId, started = false) }.let { }
            @Deprecated("Deprecated in Java")
            override fun onError(utteranceId: String?) = main.post { onPart(utteranceId, started = false, failedPart = true) }.let { }
            override fun onError(utteranceId: String?, errorCode: Int) = main.post { onPart(utteranceId, started = false, failedPart = true) }.let { }
        })
    }

    private fun whenReady(block: () -> Unit) { if (ready) block() else if (!failed) pending += block }

    // ── voices ───────────────────────────────────────────────────────────────

    /** Installed voices, best first (language of the phone first, natural before standard, offline before online). */
    fun voices(): List<VoiceInfo> {
        if (!ready) return emptyList()
        val lang = Locale.getDefault().language
        return runCatching { tts.voices.orEmpty() }.getOrDefault(emptySet())
            .map { VoiceInfo(it.name, it.locale, it.quality, it.isNetworkConnectionRequired,
                !it.features.orEmpty().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)) }
            .filter { it.installed }
            .sortedWith(compareByDescending<VoiceInfo> { it.locale.language == lang }.thenBy { it.locale.displayName }
                .thenByDescending { score(it) }.thenBy { it.name })
    }

    private fun score(v: VoiceInfo, country: String = Locale.getDefault().country): Int =
        v.quality + (if (v.needsNetwork) -150 else 0) + (if (v.locale.country.equals(country, true)) 40 else 0)

    /** The voice to read [lang] (null = the phone's language) with. */
    private fun voiceFor(lang: String?): Voice? {
        val all = runCatching { tts.voices.orEmpty() }.getOrDefault(emptySet())
            .filter { !it.features.orEmpty().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED) }
        val prefs = prefsSource()
        val chosen = all.firstOrNull { it.name == prefs.voice }
        if (lang == null || (chosen != null && chosen.locale.language == lang)) {
            if (chosen != null) return chosen
        }
        val want = lang ?: Locale.getDefault().language
        val pool = all.filter { it.locale.language == want }
        if (pool.isEmpty()) return if (lang == null) null else voiceFor(null)
        return pool.maxByOrNull { score(VoiceInfo(it.name, it.locale, it.quality, it.isNetworkConnectionRequired, true)) }
    }

    /** True when a voice for [lang] (e.g. "kn") is installed. */
    fun hasLanguage(lang: String): Boolean = ready && runCatching { tts.voices.orEmpty() }.getOrDefault(emptySet())
        .any { it.locale.language == lang && !it.features.orEmpty().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED) }

    // ── reading ──────────────────────────────────────────────────────────────

    /** Read a finished message. Tapping the same message again stops it. */
    fun speak(id: String, markdown: String) = whenReady {
        start(id, SpeechText.prepare(markdown), streaming = false)
    }

    /**
     * Read a reply as it streams: call with the text so far on every update and
     * once more with [done] = true. Sentences are read as soon as they're finished.
     */
    fun stream(id: String, text: String, done: Boolean) = whenReady {
        if (speakingId != id || streamCutter == null) {
            if (text.isBlank() && !done) return@whenReady
            streamCutter = StreamCutter()
            start(id, emptyList(), streaming = true)
        }
        val fresh = streamCutter?.feed(text, done).orEmpty()
        if (done) streamDone = true
        if (fresh.isNotEmpty()) {
            parts.addAll(fresh)
            total = parts.size
            if (!paused) enqueueFrom(queuedUpTo, flush = queuedUpTo == 0 && index == 0 && !engineBusy())
        } else if (done && !tts.isSpeaking && index >= parts.size - 1 && !paused) finish()
    }

    /** Hear a voice before choosing it. */
    fun preview(voiceName: String, sample: String) = whenReady {
        stop()
        val v = runCatching { tts.voices.orEmpty() }.getOrDefault(emptySet()).firstOrNull { it.name == voiceName } ?: return@whenReady
        tts.voice = v
        applyTuning()
        requestFocus()
        speakingId = PREVIEW
        session++
        parts = mutableListOf(SpeechPart(sample)); total = 1; index = 0; queuedUpTo = 1; streamDone = true
        tts.speak(sample, TextToSpeech.QUEUE_FLUSH, null, "$session#0")
    }

    private fun start(id: String, newParts: List<SpeechPart>, streaming: Boolean) {
        tts.stop()
        session++
        parts = newParts.toMutableList()
        total = parts.size
        index = 0
        queuedUpTo = 0
        paused = false
        error = null
        streamDone = !streaming
        if (!streaming) streamCutter = null
        if (parts.isEmpty() && !streaming) { speakingId = null; return }
        speakingId = id
        requestFocus()
        applyTuning()
        if (parts.isNotEmpty()) enqueueFrom(0, flush = true)
    }

    private fun engineBusy() = runCatching { tts.isSpeaking }.getOrDefault(false)

    private fun enqueueFrom(from: Int, flush: Boolean) {
        for (i in from until parts.size) {
            val p = parts[i]
            voiceFor(if (prefsSource().nativeLanguages) p.lang else null)?.let { v -> if (tts.voice?.name != v.name) runCatching { tts.voice = v } }
            tts.speak(p.text, if (flush && i == from) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD, null, "$session#$i")
        }
        queuedUpTo = parts.size
    }

    private fun onPart(uid: String?, started: Boolean, failedPart: Boolean = false) {
        val (s, i) = uid?.split('#')?.let { it.getOrNull(0)?.toIntOrNull() to it.getOrNull(1)?.toIntOrNull() } ?: return
        if (s != session || i == null) return
        if (started) { index = i; return }
        if (failedPart) error = "A part couldn't be read (the voice may need a download or a connection)."
        if (i >= parts.lastIndex && streamDone && !paused) finish()
    }

    private fun finish() {
        speakingId = null
        paused = false
        streamCutter = null
        abandonFocus()
    }

    fun pause() {
        if (speakingId == null || paused) return
        paused = true
        session++                      // ignore callbacks from the stopped run
        tts.stop()
        queuedUpTo = index
    }

    fun resume() {
        if (speakingId == null || !paused) return
        paused = false
        requestFocus()
        applyTuning()
        enqueueFrom(index, flush = true)
    }

    /** Jump to the next (+1) or previous (−1) part. */
    fun skip(delta: Int) {
        if (speakingId == null || parts.isEmpty()) return
        val to = (index + delta).coerceIn(0, parts.lastIndex)
        session++
        tts.stop()
        index = to
        if (!paused) { applyTuning(); enqueueFrom(to, flush = true) }
    }

    fun stop() {
        session++
        runCatching { tts.stop() }
        streamCutter = null
        finish()
    }

    /** Speed / pitch / voice changed in settings: apply now, from the current part. */
    fun retune() {
        if (speakingId != null && !paused && speakingId != PREVIEW) {
            session++
            tts.stop()
            applyTuning()
            enqueueFrom(index, flush = true)
        } else applyTuning()
    }

    private fun applyTuning() {
        val p = prefsSource()
        tts.setSpeechRate(p.rate.coerceIn(0.5f, 2.5f))
        tts.setPitch(p.pitch.coerceIn(0.5f, 2f))
    }

    // ── audio focus: duck other audio, pause for calls ──────────────────────

    private val focusListener = AudioManager.OnAudioFocusChangeListener { change ->
        main.post {
            when (change) {
                AudioManager.AUDIOFOCUS_LOSS, AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> pause()
            }
        }
    }

    private fun requestFocus() {
        val req = focus ?: AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
            .setAudioAttributes(attributes).setOnAudioFocusChangeListener(focusListener, main).build().also { focus = it }
        runCatching { audio?.requestAudioFocus(req) }
    }

    private fun abandonFocus() { focus?.let { f -> runCatching { audio?.abandonAudioFocusRequest(f) } } }

    // ── system screens ──────────────────────────────────────────────────────

    fun installVoicesIntent(): Intent = Intent(TextToSpeech.Engine.ACTION_INSTALL_TTS_DATA).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    fun systemSettingsIntent(): Intent = Intent("com.android.settings.TTS_SETTINGS").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    companion object { const val PREVIEW = "__preview__" }
}
