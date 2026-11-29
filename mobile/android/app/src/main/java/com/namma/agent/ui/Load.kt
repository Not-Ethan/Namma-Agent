package com.namma.agent.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import com.namma.agent.LocalApp
import com.namma.agent.data.Api
import com.namma.agent.data.friendly
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

/** Screen data: loading → value or error, with pull-to-refresh and silent reloads. */
class Loaded<T>(initial: T?) {
    var value by mutableStateOf(initial)
    var error by mutableStateOf<String?>(null)
    var loading by mutableStateOf(true)
    var refreshing by mutableStateOf(false)
    internal var tick by mutableIntStateOf(0)
    fun reload() { tick++ }
    fun refresh() { refreshing = true; tick++ }
}

@Composable
fun <T> rememberLoaded(vararg keys: Any?, block: suspend (Api) -> T): Loaded<T> {
    val app = LocalApp.current
    val link = app.link.value
    val state = remember(link?.profile?.id, *keys) { Loaded<T>(null) }
    LaunchedEffect(link?.profile?.id, state.tick, *keys) {
        val api = link?.api ?: return@LaunchedEffect
        if (state.value == null) state.loading = true
        try {
            state.value = block(api); state.error = null
        } catch (e: Exception) {
            state.error = e.friendly()
        } finally {
            state.loading = false; state.refreshing = false
        }
    }
    return state
}

/** Fire-and-report API actions from a screen, surfacing failures as snackbars. */
class Actions(private val scope: CoroutineScope, private val api: () -> Api?, private val snack: SnackbarHostState) {
    fun run(success: String? = null, after: () -> Unit = {}, block: suspend (Api) -> Unit) {
        val a = api() ?: return
        scope.launch {
            try {
                block(a)
                // Refresh first: showSnackbar suspends until the snackbar goes away (~4 s), and
                // leaving the screen before then cancelled the refresh (seen live: the composer
                // kept showing the old default model after it was changed).
                after()
                success?.let { snack.showSnackbar(it) }
            } catch (e: Exception) {
                snack.showSnackbar(e.friendly())
            }
        }
    }
    fun say(text: String) { scope.launch { snack.showSnackbar(text) } }
}

val LocalSnackbar = staticCompositionLocalOf { SnackbarHostState() }

@Composable
fun rememberActions(): Actions {
    val app = LocalApp.current
    val snack = LocalSnackbar.current
    val scope = rememberCoroutineScope()
    return remember(scope, snack) { Actions(scope, { app.link.value?.api }, snack) }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Refreshable(loaded: Loaded<*>, modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    PullToRefreshBox(isRefreshing = loaded.refreshing, onRefresh = { loaded.refresh() }, modifier = modifier.fillMaxSize()) {
        Box(Modifier.fillMaxSize()) { content() }
    }
}
