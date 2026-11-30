package com.pagelence.core.source

import com.pagelence.core.content.Book
import com.pagelence.core.content.BookSummary
import com.pagelence.core.content.ContentIndex
import com.pagelence.core.content.ContentManifest
import com.pagelence.core.content.ContentOutline
import com.pagelence.core.content.LocalizedText
import com.pagelence.core.content.PagelenceJson
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.StandardCopyOption
import kotlin.io.path.createDirectories
import kotlin.io.path.exists
import kotlin.io.path.isDirectory
import kotlin.io.path.readText
import kotlin.io.path.writeBytes
import kotlin.io.path.writeText
import kotlinx.serialization.Serializable

/**
 * User source settings in `filesDir/source-settings.json`.
 *
 * Deliberately outside `state.json`: source configuration is device-local and
 * must not be merged by WebDAV, while downloaded books live under their own
 * directory tree (`filesDir/downloaded/`).
 */
class SourceStore(private val file: Path) {
    fun settings(): SourceSettings = runCatching {
        if (!file.exists()) SourceSettings()
        else PagelenceJson.decodeFromString<SourceSettings>(file.readText(Charsets.UTF_8))
    }.getOrElse { SourceSettings() }

    fun save(settings: SourceSettings) {
        file.parent?.createDirectories()
        file.writeText(PagelenceJson.encodeToString(SourceSettings.serializer(), settings), Charsets.UTF_8)
    }
}

/**
 * Installed downloaded books under `root/`.
 *
 * Layout mirrors the shipped content package so [com.pagelence.core.content.FileContentRepository]
 * can read it as a second root:
 *
 * ```
 * downloaded/
 *   books-index.json       generated: books[] with size/sha256/stats + manifest facts
 *   books/<bookId>/book.json
 *   books/<bookId>/outline.json            generated: startup index (title/author/units)
 *   books/<bookId>/manifest.json            the package manifest (format 2)
 *   books/<bookId>/LICENSE-SOURCE.txt       optional, from licenses.source
 *   books/<bookId>/LICENSE-CREATOR.txt      optional, from licenses.creator
 *   books/<bookId>/cover.jpg                optional
 *   books/<bookId>/installed.json           source, sha256, install time
 * ```
 */
class DownloadedBooks(private val root: Path) {
    /** Root of the second content package passed to `FileContentRepository`. */
    val dir: Path get() = root

    private val booksDir: Path get() = root.resolve("books")

    fun list(): List<InstalledBook> {
        if (!booksDir.isDirectory()) return emptyList()
        val found = mutableListOf<InstalledBook>()
        Files.newDirectoryStream(booksDir).use { stream ->
            for (entry in stream) {
                if (!entry.isDirectory()) continue
                // `.book.tmp` / `.book.old` are staging directories used while an
                // install swaps versions; they must never become shelf entries.
                if (entry.fileName.toString().startsWith(".")) continue
                val meta = entry.resolve("installed.json")
                if (!meta.exists()) continue
                runCatching {
                    PagelenceJson.decodeFromString<InstalledBook>(meta.readText(Charsets.UTF_8))
                }.getOrNull()?.let(found::add)
            }
        }
        return found.sortedBy { it.title.zh ?: it.title.en ?: it.bookId }
    }

    fun book(bookId: String): Book? {
        val file = booksDir.resolve(bookId).resolve("book.json")
        if (!file.exists()) return null
        return runCatching {
            PagelenceJson.decodeFromString<Book>(file.readText(Charsets.UTF_8))
        }.getOrNull()
    }

    /**
     * Install or replace one book.
     *
     * The swap is staged: the new copy is written to a temp directory first, the
     * old directory is moved aside, and only then does the temp become the live
     * one. If that last move fails the old copy is put back, so a failed update
     * never leaves the reader with neither version. The index is derived and
     * rebuilt atomically afterwards; a rebuild failure is retried on the next
     * launch instead of destroying the previous index.
     */
    fun install(packageFile: BookPackage, meta: InstalledBook): InstalledBook {
        booksDir.createDirectories()
        val target = booksDir.resolve(meta.bookId)
        val temp = booksDir.resolve(".${meta.bookId}.tmp")
        val previous = booksDir.resolve(".${meta.bookId}.old")
        temp.toFile().deleteRecursively()
        previous.toFile().deleteRecursively()
        temp.createDirectories()
        temp.resolve("book.json").writeText(
            PagelenceJson.encodeToString(Book.serializer(), packageFile.book),
            Charsets.UTF_8,
        )
        temp.resolve("manifest.json").writeText(
            PagelenceJson.encodeToString(PackageManifest.serializer(), packageFile.manifest),
            Charsets.UTF_8,
        )
        packageFile.sourceLicenseText?.let {
            temp.resolve("LICENSE-SOURCE.txt").writeText(it, Charsets.UTF_8)
        }
        packageFile.creatorLicenseText?.let {
            temp.resolve("LICENSE-CREATOR.txt").writeText(it, Charsets.UTF_8)
        }
        packageFile.cover?.let { temp.resolve("cover.jpg").writeBytes(it) }
        temp.resolve("installed.json").writeText(
            PagelenceJson.encodeToString(InstalledBook.serializer(), meta),
            Charsets.UTF_8,
        )
        val hadPrevious = target.isDirectory()
        if (hadPrevious) move(target, previous)
        try {
            move(temp, target)
        } catch (error: Exception) {
            if (hadPrevious) runCatching { move(previous, target) }
            temp.toFile().deleteRecursively()
            throw error
        }
        runCatching { rebuildManifest() }
        previous.toFile().deleteRecursively()
        return meta
    }

    /** Rename, falling back to a replace when the filesystem refuses an atomic move. */
    private fun move(from: Path, to: Path) {
        runCatching { Files.move(from, to, StandardCopyOption.ATOMIC_MOVE) }
            .getOrElse { Files.move(from, to, StandardCopyOption.REPLACE_EXISTING) }
    }

    fun remove(bookId: String): Boolean {
        val target = booksDir.resolve(bookId)
        if (!target.isDirectory()) return false
        target.toFile().deleteRecursively()
        rebuildManifest()
        return true
    }

    /**
     * Rebuild `books-index.json` from the installed directories.
     *
     * One unreadable book is skipped rather than failing the whole rebuild: the
     * index is what makes the rest of the shelf visible, and a broken download
     * must not hide the books that still work.
     */
    fun rebuildManifest() {
        root.createDirectories()
        booksDir.createDirectories()
        val summaries = list().mapNotNull { installed ->
            runCatching {
                book(installed.bookId)?.let { summarize(it, installed.bookId) }
            }.getOrNull()
        }
        val manifest = ContentManifest(books = summaries)
        writeAtomically(
            root.resolve("books-index.json"),
            PagelenceJson.encodeToString(ContentManifest.serializer(), manifest),
        )
    }

    /** Temp file + rename, so a crash mid-write cannot leave a half-written index. */
    private fun writeAtomically(target: Path, text: String) {
        val temp = target.resolveSibling("${target.fileName}.tmp")
        temp.writeText(text, Charsets.UTF_8)
        move(temp, target)
    }

    private fun summarize(book: Book, bookId: String): BookSummary {
        val index = ContentIndex(book)
        val stats = index.stats()
        val dir = booksDir.resolve(bookId)
        // Packages ship only `book.json`; derive the small startup outline here
        // so an imported book gets the same shelf/store card as a shipped one
        // without parsing its body again on every cold start.
        val outlineFile = dir.resolve("outline.json")
        if (!outlineFile.exists()) {
            outlineFile.writeText(
                PagelenceJson.encodeToString(ContentOutline.serializer(), ContentOutline.from(index)),
                Charsets.UTF_8,
            )
        }
        val path = dir.resolve("book.json")
        val bytes = Files.readAllBytes(path)
        // Package format 2 stores the manifest next to the book; the shelf and
        // the detail page read level, creator, category and licences from it.
        val manifest = runCatching {
            val file = dir.resolve("manifest.json")
            if (!file.exists()) null
            else PagelenceJson.decodeFromString<PackageManifest>(file.readText(Charsets.UTF_8))
        }.getOrNull()
        return BookSummary(
            id = book.id,
            title = book.title,
            path = "books/$bookId/book.json",
            chapters = stats.chapters,
            units = stats.units,
            paragraphs = stats.paragraphs,
            sentences = stats.sentences,
            translatedSentences = stats.translatedSentences,
            words = stats.words,
            sizeBytes = bytes.size.toLong(),
            sha256 = Hashing.sha256(bytes),
            level = manifest?.level,
            levelNote = manifest?.levelNote,
            contentStatus = manifest?.contentStatus,
            creator = manifest?.creator,
            category = manifest?.category?.let { LocalizedText(zh = it.zh, en = it.en) },
            tags = manifest?.tags.orEmpty(),
            licenses = manifest?.licenses,
        )
    }
}

@Serializable
data class CachedCatalog(
    val url: String,
    val etag: String? = null,
    val fetchedAt: String,
    val catalog: SourceCatalog,
)
