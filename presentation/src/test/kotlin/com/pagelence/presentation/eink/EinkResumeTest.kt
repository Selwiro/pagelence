package com.pagelence.presentation.eink

import kotlin.test.Test
import kotlin.test.assertEquals

/** The e-ink reader must resume on the exact text page, never in quiz/grammar. */
class EinkResumeTest {
    @Test
    fun `the stored page is kept when the layout still has it`() {
        assertEquals(2, EinkResumeRules.textPage(storedPage = 2, textPageCount = 3))
        assertEquals(0, EinkResumeRules.textPage(storedPage = 0, textPageCount = 3))
    }

    @Test
    fun `a smaller screen clamps the page into the text pages`() {
        // Five text pages on the old screen, two on the new one: page 4 becomes
        // the last text page instead of the quiz page that follows it.
        assertEquals(1, EinkResumeRules.textPage(storedPage = 4, textPageCount = 2))
    }

    @Test
    fun `a unit without text pages falls back to zero`() {
        assertEquals(0, EinkResumeRules.textPage(storedPage = 3, textPageCount = 0))
        assertEquals(0, EinkResumeRules.textPage(storedPage = -1, textPageCount = 4))
    }
}
