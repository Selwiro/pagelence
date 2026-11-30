package com.pagelence.core.content

import com.pagelence.core.ContentFixtures
import com.pagelence.core.assessment.FileAssessmentRepository
import java.nio.file.Files
import java.nio.file.Path
import kotlin.io.path.createDirectories
import kotlin.io.path.writeText
import kotlin.test.Test
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * Every shipped content file declares its own format version. A reader must
 * refuse a file written for another build instead of decoding half of it — the
 * package manifest stayed on format 1 for weeks precisely because nothing did.
 */
class ContentVersionTest {
    @Test
    fun `books index with an older version is rejected`() {
        val root = content("books-index.json" to """{"schemaVersion":1,"books":[]}""")
        val error = assertFailsWith<IllegalArgumentException> {
            FileContentRepository.loadManifest(FileContentSource(root))
        }
        assertTrue(error.message.orEmpty().contains("books-index.json"), error.message)
    }

    @Test
    fun `store with an older version is rejected`() {
        val root = content("store.json" to """{"schemaVersion":1,"books":[]}""")
        val error = assertFailsWith<IllegalArgumentException> {
            FileBuiltInStoreCatalog(FileContentSource(root)).catalog()
        }
        assertTrue(error.message.orEmpty().contains("store.json"), error.message)
    }

    @Test
    fun `grammar library with an older version is rejected`() {
        val root = content(
            "books-index.json" to """{"schemaVersion":2,"books":[]}""",
            "grammar/grammar-library.json" to """{"schemaVersion":1,"points":[]}""",
        )
        val repository = FileContentRepository(FileContentSource(root))
        val error = assertFailsWith<IllegalArgumentException> { repository.grammarPoints() }
        assertTrue(error.message.orEmpty().contains("grammar-library.json"), error.message)
    }

    @Test
    fun `question bank with an older version is rejected`() {
        val root = content(
            "assessment/bank.json" to """{"schemaVersion":1,"questions":[],"passages":[]}""",
        )
        val error = assertFailsWith<IllegalArgumentException> {
            FileAssessmentRepository(FileContentSource(root)).bank()
        }
        assertTrue(error.message.orEmpty().contains("bank.json"), error.message)
    }

    @Test
    fun `a content file without a schema version is rejected by name`() {
        val root = content("books-index.json" to """{"books":[]}""")
        val error = assertFailsWith<IllegalArgumentException> {
            FileContentRepository.loadManifest(FileContentSource(root))
        }
        assertTrue(error.message.orEmpty().contains("schemaVersion is missing"), error.message)
    }

    @Test
    fun `a store file without a schema version is rejected`() {
        val root = content("store.json" to """{"books":[]}""")
        val error = assertFailsWith<IllegalArgumentException> {
            FileBuiltInStoreCatalog(FileContentSource(root)).catalog()
        }
        assertTrue(error.message.orEmpty().contains("store.json"), error.message)
        assertTrue(error.message.orEmpty().contains("schemaVersion is missing"), error.message)
    }

    @Test
    fun `outline with an unexpected version falls back to the index`() {
        val root = content(
            "books-index.json" to
                """{"schemaVersion":2,"books":[{"id":"b1","path":"books/b1/book.json","schemaVersion":2}]}""",
            "books/b1/outline.json" to """{"schemaVersion":2,"bookId":"b1","units":[]}""",
        )
        assertNull(FileContentRepository(FileContentSource(root)).outline("b1"))
    }

    /** The shipped package must pass the same gate. */
    @Test
    fun `shipped content declares the expected versions`() {
        val root = ContentFixtures.contentDir
        val manifest = FileContentRepository.loadManifest(FileContentSource(root))
        assertTrue(manifest.books.isNotEmpty())
        assertTrue(FileAssessmentRepository(FileContentSource(root)).bank().questions.isNotEmpty())
    }

    private fun content(vararg files: Pair<String, String>): Path {
        val root = Files.createTempDirectory("content-version")
        files.forEach { (name, text) ->
            val path = root.resolve(name)
            path.parent?.createDirectories()
            path.writeText(text)
        }
        return root
    }
}
