package com.namma.agent.work

import android.Manifest
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.namma.agent.MainActivity
import com.namma.agent.NammaApplication
import com.namma.agent.R
import com.namma.agent.data.Api
import com.namma.agent.data.TokenVault
import com.namma.agent.data.l
import com.namma.agent.data.objs
import com.namma.agent.data.s

/**
 * Picks up proactive messages (routines, watchers, reminders) queued for the
 * app on every linked server and shows them as notifications.
 */
class InboxWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val app = (applicationContext as NammaApplication).state
        val (servers, _) = app.store.snapshot()
        for (s in servers) {
            if (s.isDevice) continue          // the on-device agent notifies directly
            try {
                val api = Api(s.url, TokenVault.open(s.tokenEnc))
                val seen = app.store.inboxSeen(s.id)
                val items = api.get("/api/devices/inbox?after=$seen&limit=20").objs("notifications")
                if (items.isEmpty()) continue
                // First sync on a fresh install: don't flood with history.
                if (seen > 0) items.reversed().takeLast(5).forEach { n -> notify(s.displayName, n.s("title"), n.s("body"), n.l("id").toInt()) }
                app.store.setInboxSeen(s.id, items.maxOf { it.l("id") })
            } catch (_: Exception) {
                // Server asleep / unreachable: try again next period.
            }
        }
        return Result.success()
    }

    private fun notify(server: String, title: String, body: String, id: Int) {
        val ctx = applicationContext
        if (android.os.Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
        val open = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = NotificationCompat.Builder(ctx, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_namma)
            .setContentTitle(title.ifBlank { server })
            .setContentText(body.take(200))
            .setStyle(NotificationCompat.BigTextStyle().bigText(body.take(1500)))
            .setSubText(server)
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(ctx).notify(id, n)
    }

    companion object { const val CHANNEL = "agent_messages" }
}
