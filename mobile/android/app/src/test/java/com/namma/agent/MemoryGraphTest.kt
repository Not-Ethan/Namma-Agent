package com.namma.agent

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.unit.IntSize
import com.namma.agent.ui.screens.fitView
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The memory graph's Fit button: centre the shown entities in the canvas. */
class MemoryGraphTest {
    private fun onScreen(p: Offset, s: Float, pan: Offset) = p * s + pan

    @Test fun fitCentresTheGraphAndKeepsEveryNodeOnScreen() {
        val pts = listOf(Offset(-400f, -100f), Offset(900f, 300f), Offset(200f, 1200f))
        val size = IntSize(1080, 1600)
        val (s, pan) = fitView(pts, size)!!
        assertTrue(s > 0f)
        pts.forEach { val q = onScreen(it, s, pan); assertTrue("$q off screen", q.x in 0f..1080f && q.y in 0f..1600f) }
        // The bounding box's centre lands on the canvas centre.
        val c = onScreen(Offset((-400f + 900f) / 2, (-100f + 1200f) / 2), s, pan)
        assertEquals(540f, c.x, 0.5f); assertEquals(800f, c.y, 0.5f)
    }

    @Test fun fitAfterZoomingGivesTheSameViewAgain() {
        // The button used to set the scale to 0 and wait for an effect that never re-ran.
        val pts = listOf(Offset(0f, 0f), Offset(500f, 500f))
        val size = IntSize(1000, 1000)
        assertEquals(fitView(pts, size), fitView(pts, size))
        assertTrue(fitView(pts, size)!!.first > 0f)
    }

    @Test fun noFitBeforeTheCanvasIsMeasuredOrWithNothingShown() {
        assertNull(fitView(listOf(Offset(1f, 1f)), IntSize.Zero))
        assertNull(fitView(emptyList(), IntSize(100, 100)))
    }

    @Test fun aSingleEntityIsCentredWithoutDividingByZero() {
        val (s, pan) = fitView(listOf(Offset(50f, 70f)), IntSize(400, 800))!!
        val q = onScreen(Offset(50f, 70f), s, pan)
        assertEquals(200f, q.x, 0.5f); assertEquals(400f, q.y, 0.5f)
    }
}
