package com.pagelence.presentation.eink

/**
 * Layout rules shared by the e-ink shells.
 *
 * E-ink screens run from ~5 inches (≈384dp wide) to ~13 inches (≈1160dp wide)
 * with the same dp unit, so a design tuned on a small screen looks tiny and
 * cramped on a 10-inch device. The reader scales the whole UI by the window
 * width instead of bumping individual sp values: text, padding and touch
 * targets grow together, and the layout simply gets fewer dp of width.
 */
object EinkLayoutRules {
    /** Width at which the design is used as-is. */
    const val BASE_WIDTH_DP = 600f

    /** A 10-inch screen is about 1.5× a 600dp design; larger adds nothing. */
    const val MAX_SCALE = 1.5f

    /** Whole-UI scale for a window of [widthDp]; unknown widths stay at 1. */
    fun uiScale(widthDp: Int): Float =
        if (widthDp <= 0) 1f else (widthDp / BASE_WIDTH_DP).coerceIn(1f, MAX_SCALE)
}
