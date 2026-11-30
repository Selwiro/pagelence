package com.pagelence.presentation.eink

/**
 * Where an e-ink reader resumes inside a unit.
 *
 * The saved `textPage` is the exact page the reader left, counted inside the
 * text pages only. It must be clamped to the current text pages: the same book
 * on a smaller screen, or after a font change, can have fewer text pages, and
 * adding the old number to the text start used to land in the quiz or grammar
 * page. A paragraph anchor is not used to pick the page: a paragraph often
 * spans several pages, so "the page containing this paragraph" is usually its
 * first page and would rewind a reader who stopped on page three.
 */
object EinkResumeRules {
    /** Index inside the text pages for [storedPage]; 0 when there are none. */
    fun textPage(storedPage: Int, textPageCount: Int): Int =
        if (textPageCount <= 0) 0 else storedPage.coerceIn(0, textPageCount - 1)
}
