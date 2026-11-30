package com.pagelence.presentation.reader

import com.pagelence.core.prefs.TapTurnZone

/**
 * Where a tap on the reading page goes (T183).
 *
 * The reader keeps single-tap word lookup: the zones below only apply to taps
 * that land on blank space, never to a tap on a word or a sentence icon. That
 * is why the bands can be much wider than the page margin.
 */
object ReaderTapRules {
    /** What a blank tap should do. */
    enum class Zone { PREVIOUS, NEXT, MENU }

    /** A side band never gets narrower or wider than this, in dp. */
    const val MIN_BAND_DP = 56f
    const val MAX_BAND_DP = 160f

    /**
     * Left and right band widths as a fraction of the page width. The right
     * band is wider because "next page" is the dominant action and the right
     * thumb rests there; Kindle's EasyReach and WeRead's right-only default
     * follow the same asymmetry.
     */
    fun bandPercents(preset: TapTurnZone): Pair<Float, Float> = when (preset) {
        TapTurnZone.OFF -> 0f to 0f
        TapTurnZone.NARROW -> 0.12f to 0.16f
        TapTurnZone.STANDARD -> 0.20f to 0.25f
        TapTurnZone.WIDE -> 0.28f to 0.35f
    }

    /** Band widths in dp for a page of [pageWidthDp], after clamping. */
    fun bandWidthsDp(preset: TapTurnZone, pageWidthDp: Float): Pair<Float, Float> {
        if (preset == TapTurnZone.OFF || pageWidthDp <= 0f) return 0f to 0f
        val (leftPercent, rightPercent) = bandPercents(preset)
        return clampBand(leftPercent, pageWidthDp) to clampBand(rightPercent, pageWidthDp)
    }

    /**
     * Zone for a blank tap at [xDp] on a page [pageWidthDp] wide.
     *
     * [leftHanded] only swaps the two actions; the bands stay on the same sides
     * so the menu keeps its place. When the bands would meet (absurdly narrow
     * windows), the whole page falls back to the menu.
     */
    fun zoneFor(
        xDp: Float,
        pageWidthDp: Float,
        preset: TapTurnZone,
        leftHanded: Boolean = false,
    ): Zone {
        if (preset == TapTurnZone.OFF || pageWidthDp <= 0f) return Zone.MENU
        val (left, right) = bandWidthsDp(preset, pageWidthDp)
        if (left + right >= pageWidthDp) return Zone.MENU
        return when {
            xDp < left -> if (leftHanded) Zone.NEXT else Zone.PREVIOUS
            xDp > pageWidthDp - right -> if (leftHanded) Zone.PREVIOUS else Zone.NEXT
            else -> Zone.MENU
        }
    }

    private fun clampBand(percent: Float, pageWidthDp: Float): Float =
        (pageWidthDp * percent).coerceIn(MIN_BAND_DP, MAX_BAND_DP)
}
