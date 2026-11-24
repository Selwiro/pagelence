package com.pagelence.core.source

import com.pagelence.core.content.Book
import com.pagelence.core.content.BookLicense
import com.pagelence.core.content.LocalizedText
import com.pagelence.core.content.PagelenceJson
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.zip.ZipInputStream
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * `.pagelence` package reader: package format 2 only.
 *
 * A package is a ZIP with `manifest.json` and `book.json`, plus the optional
 * `LICENSE-SOURCE.txt`, `LICENSE-CREATOR.txt` and `cover.jpg`. Format 1
 * (`LICENSE`, `README.txt`, a manifest without licences) is rejected: the app
 * no longer reads it, so a maker rebuilds instead of shipping a package whose
 * licence facts cannot be shown.
 *
 * Packages come from the network and are untrusted. Entry names are checked
 * before anything is read, and total sizes are capped, so a zip bomb or a path
 * traversal is rejected instead of extracted.
 */
object BookPackageReader {
    val REQUIRED = setOf("manifest.json", "book.json")
    val OPTIONAL = setOf("LICENSE-SOURCE.txt", "LICENSE-CREATOR.txt", "cover.jpg")

    private val LEGACY_ENTRIES = setOf("LICENSE", "LICENSE.txt", "README.txt")
    private const val MAX_COVER_BYTES = 512 * 1024
    private val CEFR_LEVELS = setOf("A1", "A2", "B1", "B2", "C1", "C2")
    private val CONTENT_STATUSES = setOf("skeleton", "sample", "complete")
    private val CATEGORY_IDS = setOf("literature", "knowledge", "guides", "other")
    private val VERSION = Regex("""\d+\.\d+\.\d+""")
    private val DATE = Regex("""\d{4}-\d{2}-\d{2}""")
    private val REGION = Regex("""[A-Z]{2}""")

    /**
     * @param expectedBookId catalog entry this package is downloaded for, if any.
     * @param appVersionCode installed app's `versionCode`; a package requiring a
     *   newer app is rejected before anything is written.
     */
    fun read(
        bytes: ByteArray,
        expectedBookId: String? = null,
        appVersionCode: Int = Int.MAX_VALUE,
    ): SourceResult<BookPackage> {
        if (bytes.size > SourceLimits.MAX_PACKAGE_BYTES) {
            return SourceResult.Err(SourceError.TooLarge(bytes.size.toLong()))
        }
        val entries = LinkedHashMap<String, ByteArray>()
        var total = 0L
        try {
            ZipInputStream(ByteArrayInputStream(bytes)).use { zip ->
                var count = 0
                while (true) {
                    val entry = zip.nextEntry ?: break
                    count += 1
                    if (count > SourceLimits.MAX_ENTRIES) {
                        return SourceResult.Err(SourceError.BadPackage("too many entries"))
                    }
                    val name = entry.name
                    if (entry.isDirectory) continue
                    if (!isSafeName(name)) {
                        return SourceResult.Err(SourceError.BadPackage("unsafe entry $name"))
                    }
                    if (name !in REQUIRED && name !in OPTIONAL) {
                        val hint = if (name in LEGACY_ENTRIES) {
                            "; package format 2 uses LICENSE-SOURCE.txt and LICENSE-CREATOR.txt"
                        } else {
                            ""
                        }
                        return SourceResult.Err(SourceError.BadPackage("unexpected entry $name$hint"))
                    }
                    if (entries.containsKey(name)) {
                        return SourceResult.Err(SourceError.BadPackage("duplicate entry $name"))
                    }
                    val buffer = ByteArrayOutputStream()
                    val chunk = ByteArray(16 * 1024)
                    var entrySize = 0L
                    while (true) {
                        val read = zip.read(chunk)
                        if (read <= 0) break
                        entrySize += read
                        total += read
                        if (entrySize > SourceLimits.MAX_ENTRY_BYTES) {
                            return SourceResult.Err(SourceError.BadPackage("entry $name is too large"))
                        }
                        if (total > SourceLimits.MAX_UNCOMPRESSED_BYTES) {
                            return SourceResult.Err(SourceError.BadPackage("package expands too much"))
                        }
                        buffer.write(chunk, 0, read)
                    }
                    entries[name] = buffer.toByteArray()
                }
            }
        } catch (error: Exception) {
            return SourceResult.Err(SourceError.BadPackage(error.message ?: "unreadable zip"))
        }

        val missing = REQUIRED - entries.keys
        if (missing.isNotEmpty()) {
            return SourceResult.Err(SourceError.BadPackage("missing ${missing.joinToString()}"))
        }

        // Read the format number before strict decoding: a format 1 manifest
        // lacks the v2 fields, so a strict decode would report a missing field
        // instead of telling the maker to rebuild as format 2.
        val manifestText = entries.getValue("manifest.json").toString(Charsets.UTF_8)
        val declared = runCatching {
            val node = PagelenceJson.parseToJsonElement(manifestText) as? JsonObject
            node?.get("schemaVersion")?.jsonPrimitive?.intOrNull
        }.getOrNull()
        if (declared == null) {
            return SourceResult.Err(SourceError.BadPackage("manifest.json: schemaVersion is required"))
        }
        if (declared != PACKAGE_SCHEMA_VERSION) {
            val reason = if (declared < PACKAGE_SCHEMA_VERSION) {
                "package format $declared is no longer supported; rebuild the package as schemaVersion " +
                    PACKAGE_SCHEMA_VERSION
            } else {
                "unsupported package schemaVersion $declared; this app reads $PACKAGE_SCHEMA_VERSION"
            }
            return SourceResult.Err(SourceError.BadPackage(reason))
        }

        val manifest = runCatching {
            PagelenceJson.decodeFromString<PackageManifest>(manifestText)
        }.getOrElse {
            return SourceResult.Err(SourceError.BadPackage("manifest.json: ${it.message}"))
        }
        manifestErrors(manifest, entries, appVersionCode).firstOrNull()?.let {
            return SourceResult.Err(SourceError.BadPackage(it))
        }

        val book: Book = runCatching {
            PagelenceJson.decodeFromString<Book>(entries.getValue("book.json").toString(Charsets.UTF_8))
        }.getOrElse {
            return SourceResult.Err(SourceError.BadPackage("book.json: ${it.message}"))
        }
        if (book.id != manifest.bookId) {
            return SourceResult.Err(
                SourceError.BadPackage("book id ${book.id} != manifest ${manifest.bookId}"),
            )
        }
        titleConflict(manifest.title, book.title)?.let {
            return SourceResult.Err(SourceError.BadPackage(it))
        }
        book.author?.let {
            if (it != manifest.author) {
                return SourceResult.Err(
                    SourceError.BadPackage("book author $it != manifest ${manifest.author}"),
                )
            }
        }
        if (expectedBookId != null && manifest.bookId != expectedBookId) {
            return SourceResult.Err(
                SourceError.BadPackage("manifest bookId ${manifest.bookId} != $expectedBookId"),
            )
        }

        val cover = entries["cover.jpg"]?.let { data ->
            when {
                data.size > MAX_COVER_BYTES ->
                    return SourceResult.Err(SourceError.BadPackage("cover.jpg must be at most 512 KB"))
                !isJpeg(data) ->
                    return SourceResult.Err(SourceError.BadPackage("cover.jpg is not a JPEG"))
                else -> data
            }
        }

        return SourceResult.Ok(
            BookPackage(
                manifest = manifest,
                book = book,
                sourceLicenseText = licenseText(manifest.licenses.source, entries),
                creatorLicenseText = licenseText(manifest.licenses.creator, entries),
                cover = cover,
            ),
        )
    }

    private fun manifestErrors(
        manifest: PackageManifest,
        entries: Map<String, ByteArray>,
        appVersionCode: Int,
    ): List<String> {
        val errors = mutableListOf<String>()
        if (manifest.bookId.isBlank()) errors += "bookId is required"
        if (manifest.title.isBlank) errors += "title needs zh or en"
        if (manifest.author.isBlank()) errors += "author is required"
        if (manifest.creator.isBlank()) errors += "creator is required"
        if (manifest.level !in CEFR_LEVELS) errors += "level must be one of A1–C2"
        if (manifest.language != "en") errors += "only English books are supported (language = en)"
        if (!VERSION.matches(manifest.version)) errors += "version must be MAJOR.MINOR.PATCH"
        if (manifest.wordCount <= 0) errors += "wordCount must be positive"
        if (manifest.contentStatus !in CONTENT_STATUSES) {
            errors += "contentStatus must be skeleton, sample or complete"
        }
        if (manifest.minAppVersionCode > appVersionCode) {
            errors += "package needs app version code ${manifest.minAppVersionCode}; this app is $appVersionCode"
        }
        if (!DATE.matches(manifest.updatedAt)) errors += "updatedAt must be YYYY-MM-DD"
        manifest.category?.let {
            if (it.id !in CATEGORY_IDS) {
                errors += "category.id must be literature, knowledge, guides or other"
            }
        }

        val source = manifest.licenses.source
        if (source == null) {
            errors += "licenses.source is required"
        } else {
            if (source.type.isNullOrBlank()) errors += "licenses.source.type is required"
            if (source.type == "public-domain") {
                if (source.publicDomain.isEmpty()) {
                    errors += "licenses.source.publicDomain is required for public-domain text"
                } else {
                    val bad = source.publicDomain.filter { !REGION.matches(it) }
                    if (bad.isNotEmpty()) {
                        errors += "licenses.source.publicDomain has invalid region(s): ${bad.joinToString()}"
                    }
                }
            }
            source.file?.let {
                if (!entries.containsKey(it)) errors += "licenses.source.file $it is missing from the package"
            }
        }

        val creator = manifest.licenses.creator
        if (creator == null) {
            errors += "licenses.creator is required"
        } else {
            if (creator.type.isNullOrBlank()) errors += "licenses.creator.type is required"
            if (creator.url.isNullOrBlank() && creator.text.isNullOrBlank() && creator.file.isNullOrBlank()) {
                errors += "licenses.creator needs one of url, text or file"
            }
            if ((creator.type == "custom" || creator.type == "all-rights-reserved") && creator.name.isNullOrBlank()) {
                errors += "licenses.creator.name is required for ${creator.type}"
            }
            creator.file?.let {
                if (!entries.containsKey(it)) errors += "licenses.creator.file $it is missing from the package"
            }
        }
        return errors
    }

    /** The same title must not drift between the manifest and the book. */
    private fun titleConflict(manifest: LocalizedText, book: LocalizedText): String? {
        if (manifest.zh != null && book.zh != null && manifest.zh != book.zh) {
            return "book title.zh differs from the manifest"
        }
        if (manifest.en != null && book.en != null && manifest.en != book.en) {
            return "book title.en differs from the manifest"
        }
        return null
    }

    /** Full licence text carried in the package, else the inline `text` field. */
    private fun licenseText(license: BookLicense?, entries: Map<String, ByteArray>): String? {
        if (license == null) return null
        license.file?.let { name ->
            entries[name]?.let { return it.toString(Charsets.UTF_8) }
        }
        return license.text?.takeIf { it.isNotBlank() }
    }

    private fun isJpeg(data: ByteArray): Boolean =
        data.size >= 3 &&
            data[0] == 0xFF.toByte() &&
            data[1] == 0xD8.toByte() &&
            data[2] == 0xFF.toByte()

    private fun isSafeName(name: String): Boolean {
        if (name.isBlank()) return false
        if (name.startsWith("/") || name.startsWith("\\")) return false
        if (name.contains("..")) return false
        if (name.contains('\\')) return false
        return true
    }
}
