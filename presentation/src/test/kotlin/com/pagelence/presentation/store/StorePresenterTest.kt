package com.pagelence.presentation.store

import com.pagelence.core.content.Book
import com.pagelence.core.content.BookLicense
import com.pagelence.core.content.BookLicenses
import com.pagelence.core.content.FileBuiltInStoreCatalog
import com.pagelence.core.content.FileContentRepository
import com.pagelence.core.content.LocalizedText
import com.pagelence.core.source.BookPackage
import com.pagelence.core.source.DownloadedBooks
import com.pagelence.core.source.ImportedSource
import com.pagelence.core.source.InstalledBook
import com.pagelence.core.source.OfflineHttpFetcher
import com.pagelence.core.source.PACKAGE_SCHEMA_VERSION
import com.pagelence.core.source.PackageManifest
import com.pagelence.core.source.SourceManager
import com.pagelence.core.source.SourceStore
import com.pagelence.uim3.UiLanguage
import com.pagelence.uim3.stringsFor
import java.nio.file.Files
import java.nio.file.Path
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class StorePresenterTest {
    private val contentDir: Path = Path.of(
        System.getProperty("pagelence.contentDir") ?: "../content",
    ).toAbsolutePath().normalize()

    private fun presenter(): StorePresenter {
        val content = FileContentRepository(contentDir)
        val dir = Files.createTempDirectory("pagelence-store")
        return StorePresenter(
            content = content,
            sources = SourceManager(
                fetcher = OfflineHttpFetcher(),
                settingsStore = SourceStore(dir.resolve("source-settings.json")),
                downloads = DownloadedBooks(dir.resolve("downloaded")),
                cacheDir = dir.resolve("cache"),
                appVersionCode = 1,
            ),
            catalog = FileBuiltInStoreCatalog(contentDir),
            strings = stringsFor(UiLanguage.ZH),
            language = UiLanguage.ZH,
        )
    }

    @Test
    fun `the built-in shelf lists shipped and planned books`() {
        val books = presenter().builtIn()

        assertEquals(5, books.size)
        val available = books.filter { it.available }
        assertEquals(2, available.size)
        val dolittle = available.first { it.id == "doctor-dolittle-1920" }
        assertEquals(103, dolittle.unitCount)
        assertTrue(dolittle.title.isNotBlank())
        assertTrue(books.any { !it.available }, "planned books stay visible")
    }

    @Test
    fun `an empty catalog still returns a usable store state`() {
        val state = presenter().store(snapshots = emptyList())

        assertTrue(state.books.isEmpty())
        assertTrue(state.builtIn.isNotEmpty())
        assertEquals(false, state.refreshing)
    }

    @Test
    fun `a finished book is marked in the store shelf`() {
        val books = presenter().builtIn(finishedIds = setOf("doctor-dolittle-1920"))

        assertTrue(books.first { it.id == "doctor-dolittle-1920" }.finished)
        assertTrue(books.none { it.id == "alice-1866" && it.finished })
    }

    @Test
    fun `an imported book carries the same card facts as a built-in one`() {
        val dir = Files.createTempDirectory("pagelence-store")
        val downloads = installImported(dir)
        val content = FileContentRepository(contentDir, extraContentDir = downloads.dir)
        val presenter = StorePresenter(
            content = content,
            sources = SourceManager(
                fetcher = OfflineHttpFetcher(),
                settingsStore = SourceStore(dir.resolve("source-settings.json")),
                downloads = downloads,
                cacheDir = dir.resolve("cache"),
                appVersionCode = 1,
            ),
            catalog = FileBuiltInStoreCatalog(contentDir),
            strings = stringsFor(UiLanguage.ZH),
            language = UiLanguage.ZH,
        )

        val card = presenter
            .store(snapshots = emptyList(), finishedIds = setOf("imported-one"))
            .installed
            .single()

        assertEquals("导入的书", card.title)
        assertEquals("An Imported Book", card.coverTitle)
        assertEquals("A. Writer", card.author)
        assertEquals("B1", card.level)
        assertEquals("一本导入的书。", card.description)
        assertEquals("本地导入", card.sourceName)
        assertEquals("导", card.monogram)
        assertEquals(0, card.units)
        assertTrue(card.finished)
        assertNull(card.coverPath, "a package without cover.jpg falls back to the typographic cover")
    }

    /** Install one package the way the import flow does, without a zip round-trip. */
    private fun installImported(dir: Path): DownloadedBooks {
        val downloads = DownloadedBooks(dir.resolve("downloaded"))
        val book = Book(
            id = "imported-one",
            title = LocalizedText(zh = "导入的书", en = "An Imported Book"),
            author = "A. Writer",
            description = LocalizedText(zh = "一本导入的书。", en = "An imported book."),
        )
        val manifest = PackageManifest(
            schemaVersion = PACKAGE_SCHEMA_VERSION,
            bookId = book.id,
            title = book.title,
            author = "A. Writer",
            creator = "Tester",
            level = "B1",
            language = "en",
            version = "1.0.0",
            wordCount = 0,
            contentStatus = "skeleton",
            minAppVersionCode = 0,
            updatedAt = "2026-11-25",
            licenses = BookLicenses(
                source = BookLicense(type = "public-domain", publicDomain = listOf("CN", "US")),
                creator = BookLicense(type = "CC-BY-SA-4.0"),
            ),
        )
        downloads.install(
            BookPackage(manifest = manifest, book = book),
            InstalledBook(
                bookId = book.id,
                title = book.title,
                sourceId = ImportedSource.LOCAL,
                sha256 = "a".repeat(64),
                installedAt = "2026-11-25T00:00:00Z",
                level = "B1",
            ),
        )
        return downloads
    }
}
