package com.namma.agent

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import com.namma.agent.data.AppState
import com.namma.agent.ui.NammaRoot
import com.namma.agent.ui.theme.NammaTheme

val LocalApp = staticCompositionLocalOf<AppState> { error("AppState not provided") }

/** A `namma://pair?url=…&code=…` link (from the pairing QR) waiting to be used. */
data class PairRequest(val url: String, val code: String)

class MainActivity : ComponentActivity() {
    private val pending = mutableStateOf<PairRequest?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        val splash = installSplashScreen()
        super.onCreate(savedInstanceState)
        val app = (application as NammaApplication).state
        splash.setKeepOnScreenCondition { !app.ready.value }
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
        )
        handleIntent(intent)
        ProcessLifecycleOwner.get().lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) { app.link.value?.socket?.nudge(); app.refreshConfig() }
        })
        setContent {
            val theme by app.store.theme.collectAsState(initial = "dynamic")
            val dark by app.store.dark.collectAsState(initial = "system")
            CompositionLocalProvider(LocalApp provides app) {
                NammaTheme(theme, dark) {
                    NammaRoot(pairRequest = pending.value, onPairConsumed = { pending.value = null },
                        openSession = intent?.getStringExtra(EXTRA_SESSION))
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIntent(intent)
    }

    private fun handleIntent(intent: Intent?) {
        val data: Uri = intent?.data ?: return
        com.namma.agent.data.parsePairingLink(data.toString())?.let { pending.value = it }
    }

    companion object {
        const val EXTRA_SESSION = "open_session"
    }
}
