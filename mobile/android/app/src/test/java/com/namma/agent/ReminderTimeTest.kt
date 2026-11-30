package com.namma.agent

import com.namma.agent.device.ToolError
import com.namma.agent.device.reminderDueMillis
import com.namma.agent.device.reminderLabel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import java.time.LocalDateTime
import java.time.ZoneId

class ReminderTimeTest {
    private val zone = ZoneId.of("Asia/Kolkata")
    private fun millis(iso: String) = LocalDateTime.parse(iso).atZone(zone).toInstant().toEpochMilli()

    @Test
    fun aReminderAt9pmIsLabelled2100Not2059() {
        // 2026-11-30 launch recording: "remind me at 9 PM" was confirmed as 20:59.
        val now = millis("2026-11-30T08:16:30") + 417          // mid-second, like a real clock
        val due = reminderDueMillis(0, "2026-11-30T21:00", now, zone)
        assertEquals(millis("2026-11-30T21:00:00"), due)
        assertEquals("Mon 30 Nov, 21:00", reminderLabel(due, zone))
    }

    @Test
    fun inMinutesCountsFromNow() {
        val now = millis("2026-11-30T08:00:00")
        assertEquals(millis("2026-11-30T08:45:00"), reminderDueMillis(45, "", now, zone))
    }

    @Test
    fun aPastOrUnreadableTimeIsAnError() {
        val now = millis("2026-11-30T22:00:00")
        assertThrows(ToolError::class.java) { reminderDueMillis(0, "2026-11-30T21:00", now, zone) }
        assertThrows(ToolError::class.java) { reminderDueMillis(0, "tonight", now, zone) }
        assertThrows(ToolError::class.java) { reminderDueMillis(0, "", now, zone) }
    }
}
