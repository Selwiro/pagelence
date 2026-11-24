package com.pagelence.presentation.book

import com.pagelence.uim3.UiLanguage
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class LicenseLabelsTest {
    @Test
    fun `four source licence types have zh labels`() {
        assertEquals("公有领域", licenseTypeLabel("public-domain", UiLanguage.ZH))
        assertEquals("授权使用", licenseTypeLabel("permission", UiLanguage.ZH))
        assertEquals("原创", licenseTypeLabel("original", UiLanguage.ZH))
        assertEquals("仅限本机", licenseTypeLabel("personal-use", UiLanguage.ZH))
    }

    @Test
    fun `four source licence types have en labels`() {
        assertEquals("Public domain", licenseTypeLabel("public-domain", UiLanguage.EN))
        assertEquals("By permission", licenseTypeLabel("permission", UiLanguage.EN))
        assertEquals("Original", licenseTypeLabel("original", UiLanguage.EN))
        assertEquals("Personal use", licenseTypeLabel("personal-use", UiLanguage.EN))
    }

    @Test
    fun `an unknown type falls back instead of failing`() {
        assertNull(licenseTypeLabel("CC-BY-4.0", UiLanguage.ZH))
    }
}
