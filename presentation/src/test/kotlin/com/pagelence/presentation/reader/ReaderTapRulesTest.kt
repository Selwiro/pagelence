package com.pagelence.presentation.reader

import com.pagelence.core.prefs.TapTurnZone
import kotlin.test.Test
import kotlin.test.assertEquals

class ReaderTapRulesTest {
    private val phoneWidth = 411f

    @Test
    fun standardPresetUsesAFifthAndAQuarterOfThePage() {
        val (left, right) = ReaderTapRules.bandWidthsDp(TapTurnZone.STANDARD, phoneWidth)
        assertEquals(82.2f, left, 0.01f)
        assertEquals(102.75f, right, 0.01f)
    }

    @Test
    fun presetsWidenTheBandsInOrder() {
        val narrow = ReaderTapRules.bandWidthsDp(TapTurnZone.NARROW, phoneWidth)
        val standard = ReaderTapRules.bandWidthsDp(TapTurnZone.STANDARD, phoneWidth)
        val wide = ReaderTapRules.bandWidthsDp(TapTurnZone.WIDE, phoneWidth)
        // 12% of 411dp is 49.3dp, below the 56dp floor, so the left band is clamped.
        assertEquals(ReaderTapRules.MIN_BAND_DP, narrow.first, 0.01f)
        assertEquals(65.76f, narrow.second, 0.01f)
        assertEquals(115.08f, wide.first, 0.01f)
        assertEquals(143.85f, wide.second, 0.01f)
        assert(narrow.first < standard.first && standard.first < wide.first)
        assert(narrow.second < standard.second && standard.second < wide.second)
    }

    @Test
    fun bandsNeverGetTinierThanTheTouchFloor() {
        // 20% of a 200dp window would be 40dp; the floor keeps it hittable.
        val (left, right) = ReaderTapRules.bandWidthsDp(TapTurnZone.STANDARD, 200f)
        assertEquals(ReaderTapRules.MIN_BAND_DP, left, 0.01f)
        assertEquals(ReaderTapRules.MIN_BAND_DP, right, 0.01f)
    }

    @Test
    fun bandsAreCappedOnTablets() {
        // 25% of 1200dp is 300dp; the cap keeps the middle menu zone usable.
        val (left, right) = ReaderTapRules.bandWidthsDp(TapTurnZone.WIDE, 1200f)
        assertEquals(ReaderTapRules.MAX_BAND_DP, left, 0.01f)
        assertEquals(ReaderTapRules.MAX_BAND_DP, right, 0.01f)
    }

    @Test
    fun tapsRouteToTheBandsAndTheMiddle() {
        assertEquals(
            ReaderTapRules.Zone.PREVIOUS,
            ReaderTapRules.zoneFor(10f, phoneWidth, TapTurnZone.STANDARD),
        )
        assertEquals(
            ReaderTapRules.Zone.MENU,
            ReaderTapRules.zoneFor(200f, phoneWidth, TapTurnZone.STANDARD),
        )
        assertEquals(
            ReaderTapRules.Zone.NEXT,
            ReaderTapRules.zoneFor(400f, phoneWidth, TapTurnZone.STANDARD),
        )
        // Just inside each band turns a page; just inside the middle does not.
        assertEquals(
            ReaderTapRules.Zone.PREVIOUS,
            ReaderTapRules.zoneFor(70f, phoneWidth, TapTurnZone.STANDARD),
        )
        assertEquals(
            ReaderTapRules.Zone.MENU,
            ReaderTapRules.zoneFor(90f, phoneWidth, TapTurnZone.STANDARD),
        )
        assertEquals(
            ReaderTapRules.Zone.NEXT,
            ReaderTapRules.zoneFor(320f, phoneWidth, TapTurnZone.STANDARD),
        )
        assertEquals(
            ReaderTapRules.Zone.MENU,
            ReaderTapRules.zoneFor(300f, phoneWidth, TapTurnZone.STANDARD),
        )
    }

    @Test
    fun leftHandedSwapsTheBandsButNotTheMiddle() {
        assertEquals(
            ReaderTapRules.Zone.NEXT,
            ReaderTapRules.zoneFor(10f, phoneWidth, TapTurnZone.STANDARD, leftHanded = true),
        )
        assertEquals(
            ReaderTapRules.Zone.PREVIOUS,
            ReaderTapRules.zoneFor(400f, phoneWidth, TapTurnZone.STANDARD, leftHanded = true),
        )
        assertEquals(
            ReaderTapRules.Zone.MENU,
            ReaderTapRules.zoneFor(200f, phoneWidth, TapTurnZone.STANDARD, leftHanded = true),
        )
    }

    @Test
    fun offAlwaysOpensTheMenu() {
        (0..10).forEach { step ->
            assertEquals(
                ReaderTapRules.Zone.MENU,
                ReaderTapRules.zoneFor(step * 41.1f, phoneWidth, TapTurnZone.OFF),
            )
        }
    }

    @Test
    fun collapsedBandsNeverStealTheMenu() {
        // 56dp + 56dp does not fit in a 100dp window.
        assertEquals(
            ReaderTapRules.Zone.MENU,
            ReaderTapRules.zoneFor(5f, 100f, TapTurnZone.STANDARD),
        )
        assertEquals(
            ReaderTapRules.Zone.MENU,
            ReaderTapRules.zoneFor(5f, 0f, TapTurnZone.STANDARD),
        )
    }
}
