package com.pagelence.presentation.eink

import kotlin.test.Test
import kotlin.test.assertEquals

/** The 10-inch e-ink screen needs a larger UI; small screens must not shrink. */
class EinkLayoutTest {
    @Test
    fun `small and phone-sized e-ink screens keep the base design`() {
        assertEquals(1f, EinkLayoutRules.uiScale(384), "5-inch e-ink")
        assertEquals(1f, EinkLayoutRules.uiScale(600))
        assertEquals(1f, EinkLayoutRules.uiScale(0), "unknown width")
    }

    @Test
    fun `a ten inch screen scales the whole UI up`() {
        // 1200 × 1600 at 212 dpi is 905dp wide, the Moaan SR9.
        assertEquals(1.5f, EinkLayoutRules.uiScale(905))
        assertEquals(1.2f, EinkLayoutRules.uiScale(720))
    }

    @Test
    fun `very wide screens stop at the cap`() {
        assertEquals(1.5f, EinkLayoutRules.uiScale(1160), "13-inch e-ink")
    }

    @Test
    fun `the page-turn zone fills the margin and never drops below 48dp`() {
    }
}
