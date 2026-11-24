package com.pagelence.presentation.book

import com.pagelence.uim3.UiLanguage

/**
 * Reader-facing name of an `licenses.source.type`.
 *
 * Unknown values return null so the caller can fall back to `license.name` or
 * the raw type; a self-made package with a new licence id must never crash the
 * book page.
 */
internal fun licenseTypeLabel(type: String?, language: UiLanguage): String? = when (type) {
    "public-domain" -> if (language == UiLanguage.ZH) "公有领域" else "Public domain"
    "permission" -> if (language == UiLanguage.ZH) "授权使用" else "By permission"
    "original" -> if (language == UiLanguage.ZH) "原创" else "Original"
    "personal-use" -> if (language == UiLanguage.ZH) "仅限本机" else "Personal use"
    else -> null
}
