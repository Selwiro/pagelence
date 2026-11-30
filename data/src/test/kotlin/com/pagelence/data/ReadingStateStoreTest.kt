package com.pagelence.data

import com.pagelence.core.content.HintExample
import com.pagelence.core.lookup.LookupEntry
import com.pagelence.core.lookup.LookupHistoryRules
import com.pagelence.core.prefs.Language
import com.pagelence.core.prefs.Preferences
import com.pagelence.core.progress.Annotation
import com.pagelence.core.progress.AnnotationKind
import com.pagelence.core.progress.AnnotationRules
import com.pagelence.core.progress.BookProgress
import com.pagelence.core.progress.CefrLevel
import com.pagelence.core.progress.DailyActivity
import com.pagelence.core.progress.LevelSource
import com.pagelence.core.progress.ReaderPhase
import com.pagelence.core.progress.ReaderPosition
import com.pagelence.core.progress.ReadingStateCodec
import com.pagelence.core.wordcards.ReviewGrade
import com.pagelence.core.wordcards.Srs
import com.pagelence.core.wordcards.WordCard
import java.io.File
import java.nio.file.Files
import java.time.LocalDate
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ReadingStateStoreTest {
    private fun tempStore(
        file: java.io.File,
        now: () -> String = { "2026-11-19T01:00:00Z" },
    ) = ReadingStateStore(file, now = now, newDeviceId = { "device-test" })

    private fun card(createdAt: String = "2026-11-19T01:00:00Z") = WordCard(
        id = WordCard.idOf("doctor-dolittle-1920", "chapter-01-p002", "chapter-01-p002-folks"),
        bookId = "doctor-dolittle-1920",
        paragraphId = "chapter-01-p002",
        hintId = "chapter-01-p002-folks",
        unitId = "chapter-01-u01",
        term = "skiff",
        lemma = "skiff",
        pos = "noun",
        zh = "小艇",
        en = "A small open boat.",
        ipa = "skɪf",
        example = HintExample(en = "He fished from a skiff.", zh = "他驾着小艇捕鱼。"),
        createdAt = createdAt,
        updatedAt = createdAt,
    )

    private fun lookup(term: String = "skiff", at: String = "2026-11-22T08:00:00Z") = LookupEntry(
        id = LookupHistoryRules.idOf("doctor-dolittle-1920", term, term),
        bookId = "doctor-dolittle-1920",
        unitId = "chapter-01-u01",
        paragraphId = "chapter-01-p002",
        sentenceNumber = 3,
        term = term,
        lemma = term,
        start = 4,
        end = 9,
        gloss = "小艇",
        ipa = "skɪf",
        lookedUpAt = at,
    )

    @Test
    fun `lookup history survives a restart and can be cleared`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val first = tempStore(file)
        val repository = StateLookupHistoryRepository(first)
        repository.record(lookup())
        repository.record(lookup(term = "boat", at = "2026-11-22T09:00:00Z"))

        val reopened = StateLookupHistoryRepository(tempStore(file))
        assertEquals(listOf("boat", "skiff"), reopened.all().map { it.term })
        assertEquals(3, reopened.all().first().sentenceNumber)

        reopened.clear()
        assertTrue(StateLookupHistoryRepository(tempStore(file)).all().isEmpty())
    }

    @Test
    fun `progress survives a restart`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val first = tempStore(file)
        val progress = BookProgress(
            bookId = "doctor-dolittle-1920",
            paragraphId = "chapter-01-p003",
            readUnitIds = listOf("chapter-01-u01"),
        )
        StateProgressRepository(first).save(progress)

        val reopened = StateProgressRepository(tempStore(file))
        val restored = reopened.progress("doctor-dolittle-1920")
        assertEquals(progress.bookId, restored.bookId)
        assertEquals(progress.paragraphId, restored.paragraphId)
        assertEquals(progress.readUnitIds, restored.readUnitIds)
        assertNotNull(restored.lastReadAt, "saving stamps lastReadAt for recent reading")
        assertEquals("device-test", tempStore(file).state().deviceId)
    }

    @Test
    fun `reader position survives a restart with phase page and quiz answers`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val first = tempStore(file)
        val position = ReaderPosition(
            unitId = "chapter-01-u01",
            phase = ReaderPhase.QUIZ,
            textPage = 2,
            textProgress = 0.4f,
            quizAnswers = mapOf(0 to 1, 1 to 2),
            quizSubmitted = false,
            grammarReached = false,
        )
        StateProgressRepository(first).save(
            BookProgress(
                bookId = "doctor-dolittle-1920",
                paragraphId = "chapter-01-p003",
                readUnitIds = listOf("chapter-01-u01"),
                reader = position,
            ),
        )

        val restored = StateProgressRepository(tempStore(file))
            .progress("doctor-dolittle-1920")
            .reader
        assertEquals(position, restored)
    }

    @Test
    fun `loading the state file writes a backup`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val first = tempStore(file)
        StateProgressRepository(first).save(
            BookProgress(bookId = "doctor-dolittle-1920", readUnitIds = listOf("chapter-01-u01")),
        )
        val backup = File(file.parentFile, "state.json.bak")
        assertFalse(backup.exists())

        val reopened = tempStore(file)
        assertTrue(backup.isFile)
        val decoded = ReadingStateCodec.decode(backup.readText(Charsets.UTF_8))?.state
        assertEquals(listOf("chapter-01-u01"), decoded?.books?.get("doctor-dolittle-1920")?.readUnitIds)
        assertEquals(1, reopened.state().books.size)
    }

    @Test
    fun `a corrupt main file is restored from the backup`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val first = tempStore(file)
        StateProgressRepository(first).save(
            BookProgress(bookId = "doctor-dolittle-1920", readUnitIds = listOf("chapter-01-u01")),
        )
        tempStore(file) // load once so the backup exists
        file.writeText("{ definitely not json", Charsets.UTF_8)

        val recovered = tempStore(file)
        assertTrue(recovered.recoveredFromBackup)
        assertFalse(recovered.corruptWithoutBackup)
        assertEquals(
            listOf("chapter-01-u01"),
            StateProgressRepository(recovered).progress("doctor-dolittle-1920").readUnitIds,
        )
        assertTrue(File(file.parentFile, "state.json.corrupt").isFile)
        assertNotNull(ReadingStateCodec.decode(file.readText(Charsets.UTF_8)))
        // The main file is healed, so the next launch does not report again.
        val next = tempStore(file)
        assertFalse(next.recoveredFromBackup)
        assertFalse(next.corruptWithoutBackup)
    }

    @Test
    fun `corrupt main and backup start empty and flag the damage`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val first = tempStore(file)
        StateProgressRepository(first).save(
            BookProgress(bookId = "doctor-dolittle-1920", readUnitIds = listOf("chapter-01-u01")),
        )
        tempStore(file) // create the backup
        file.writeText("{ broken", Charsets.UTF_8)
        File(file.parentFile, "state.json.bak").writeText("also broken", Charsets.UTF_8)

        val empty = tempStore(file)
        assertFalse(empty.recoveredFromBackup)
        assertTrue(empty.corruptWithoutBackup)
        assertTrue(empty.state().books.isEmpty())
        assertTrue(File(file.parentFile, "state.json.corrupt").isFile)
    }

    @Test
    fun `cards survive a restart and keep their tombstone`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val first = tempStore(file)
        val cards = StateWordCardRepository(first)
        cards.add(card())
        assertTrue(cards.isCollected("doctor-dolittle-1920", "chapter-01-p002", "chapter-01-p002-folks"))

        cards.remove(card().id, "2026-11-19T02:00:00Z")

        val reopened = StateWordCardRepository(tempStore(file))
        assertTrue(reopened.list("doctor-dolittle-1920").isEmpty())
        assertEquals(1, reopened.list("doctor-dolittle-1920", includeDeleted = true).size)
        assertFalse(reopened.isCollected("doctor-dolittle-1920", "chapter-01-p002", "chapter-01-p002-folks"))
        assertEquals(1, reopened.all(includeDeleted = true).size)
    }

    @Test
    fun `cards merge by lemma in the state file`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val cards = StateWordCardRepository(tempStore(file))
        val dogs = card().copy(
            id = WordCard.idOf("doctor-dolittle-1920", "p1", "h1"),
            paragraphId = "p1",
            hintId = "h1",
            term = "dogs",
            lemma = "dog",
        )
        val dog = card().copy(
            id = WordCard.idOf("doctor-dolittle-1920", "p2", "h2"),
            paragraphId = "p2",
            hintId = "h2",
            term = "dog",
            lemma = "dog",
        )

        assertEquals(dogs.id, cards.add(dogs).id)
        assertEquals(dogs.id, cards.add(dog).id)
        assertEquals(1, cards.list("doctor-dolittle-1920").size)
        assertEquals(dogs.id, cards.find("doctor-dolittle-1920", "dog", "dog")?.id)
    }

    @Test
    fun `re-adding a card keeps createdAt and clears the tombstone`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val cards = StateWordCardRepository(tempStore(file))
        cards.add(card())
        cards.remove(card().id, "2026-11-19T02:00:00Z")
        val restored = cards.add(card(createdAt = "2026-11-19T03:00:00Z"))

        assertEquals("2026-11-19T01:00:00Z", restored.createdAt)
        assertFalse(restored.isDeleted)
        assertEquals(1, cards.list("doctor-dolittle-1920").size)
    }

    @Test
    fun `a graded card keeps its schedule across a restart`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val first = tempStore(file)
        val cards = StateWordCardRepository(first)
        cards.add(card())

        val graded = Srs.grade(cards.get(card().id)!!, ReviewGrade.GOOD, LocalDate.of(2026, 11, 22), "2026-11-22T02:00:00Z")
        cards.add(graded)

        val reopened = StateWordCardRepository(tempStore(file))
        val stored = assertNotNull(reopened.get(card().id))
        assertEquals("2026-11-23", stored.dueAt)
        assertEquals(1, stored.intervalDays)
        assertEquals(1, stored.reviews)
        assertEquals(ReviewGrade.GOOD, stored.lastGrade)
        assertEquals("2026-11-22T02:00:00Z", stored.lastReviewedAt)
        assertFalse(Srs.isDue(stored, LocalDate.of(2026, 11, 22)), "scheduled for tomorrow")
    }

    @Test
    fun `a card without a schedule reads as new and immediately due`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val cards = StateWordCardRepository(tempStore(file))
        cards.add(card())

        val stored = assertNotNull(StateWordCardRepository(tempStore(file)).get(card().id))
        assertNull(stored.dueAt)
        assertEquals(0, stored.reviews)
        assertEquals(Srs.DEFAULT_EASE, stored.ease)
        assertTrue(Srs.isDue(stored, LocalDate.of(2026, 11, 22)))
    }

    @Test
    fun `preferences survive a restart`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val prefs = Preferences(
            language = Language.EN,
            handledOffers = listOf("pilot"),
        )
        StatePreferencesRepository(tempStore(file)).save(prefs)

        assertEquals(prefs, StatePreferencesRepository(tempStore(file)).preferences())
    }

    @Test
    fun `updatedAt moves on every write`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        var clock = "2026-11-19T01:00:00Z"
        val store = tempStore(file) { clock }
        val progress = StateProgressRepository(store)
        progress.save(BookProgress("book", readUnitIds = listOf("u1")))
        assertEquals("2026-11-19T01:00:00Z", store.state().updatedAt)

        clock = "2026-11-19T02:00:00Z"
        progress.save(BookProgress("book", readUnitIds = listOf("u1", "u2")))
        assertEquals("2026-11-19T02:00:00Z", store.state().updatedAt)
    }

    @Test
    fun `corrupt state falls back to an empty document`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        file.writeText("{not json")
        val store = tempStore(file)
        assertEquals("device-test", store.state().deviceId)
        assertTrue(store.state().books.isEmpty())
        assertTrue(store.state().wordCards.isEmpty())
    }

    @Test
    fun `v1 state is migrated in place without losing anything`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        file.writeText(javaClass.getResource("/state-v1.json")!!.readText())

        val state = tempStore(file).state()
        assertEquals(2, state.schemaVersion)
        assertEquals("device-legacy", state.deviceId)
        assertEquals("chapter-01-p003", state.progress("doctor-dolittle-1920").paragraphId)
        assertEquals(
            listOf("chapter-01-u01", "chapter-01-u02"),
            state.progress("doctor-dolittle-1920").readUnitIds,
        )
        val card = state.wordCards.single()
        assertEquals("folks", card.term)
        assertEquals("fəʊks", card.ipa)
        assertEquals(Language.EN, state.preferences.language)
        assertEquals("large", state.preferences.fontSize.name.lowercase())
        assertTrue(state.preferences.levelOnboardingDone, "old users are not prompted for a level")
        assertTrue(file.readText().contains("\"schemaVersion\":2"), "the file is upgraded on load")
        assertEquals(state, ReadingStateCodec.decodeOrNull(file.readText()))
    }

    @Test
    fun `a state from a newer build keeps its known fields and is not rewritten`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val future = javaClass.getResource("/state-v1.json")!!.readText()
            .replace("\"schemaVersion\": 1", "\"schemaVersion\": 3")
        file.writeText(future)

        val state = tempStore(file).state()
        assertEquals(3, state.schemaVersion)
        assertEquals("chapter-01-p003", state.progress("doctor-dolittle-1920").paragraphId)
        assertEquals("folks", state.wordCards.single().term)
        assertTrue(file.readText().contains("\"schemaVersion\": 3"), "the newer file is left alone")
    }

    @Test
    fun `level and daily activity survive a restart`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val first = StateReadingProfileRepository(tempStore(file))
        first.setLevel(CefrLevel.B1, LevelSource.QUICK, 88, "2026-11-19T03:00:00Z")
        first.recordReadingDay("2026-11-18")
        first.recordReadingDay("2026-11-19")
        first.recordCompletedUnit("2026-11-19")
        first.recordCompletedUnit("2026-11-19")
        first.recordReadingSeconds("2026-11-19", 420)
        first.recordReadingSeconds("2026-11-19", 30)
        first.setDailyGoal(15)

        val restored = StateReadingProfileRepository(tempStore(file)).profile()
        assertEquals(CefrLevel.B1, restored.selfLevel)
        assertEquals(LevelSource.QUICK, restored.levelSource)
        assertEquals(88, restored.levelScore)
        assertEquals("2026-11-19T03:00:00Z", restored.levelUpdatedAt)
        assertEquals(2, restored.readingDays)
        assertEquals(2, restored.activity("2026-11-19").completedUnits)
        assertEquals(450, restored.activity("2026-11-19").readingSeconds)
        assertEquals(15, restored.dailyGoalMinutes)
    }

    @Test
    fun `snapshot json carries v2 fields and can be decoded as an export`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val store = tempStore(file)
        val profile = StateReadingProfileRepository(store)
        profile.setLevel(CefrLevel.A2, LevelSource.SELF, null, "2026-11-19T03:00:00Z")
        profile.recordCompletedUnit("2026-11-19")
        StateWordCardRepository(store).add(card())

        val snapshot = store.snapshotJson()
        val decoded = requireNotNull(ReadingStateCodec.decode(snapshot)).state
        assertEquals(CefrLevel.A2, decoded.selfLevel)
        assertEquals(LevelSource.SELF, decoded.levelSource)
        assertEquals(DailyActivity(1), decoded.dailyActivity.getValue("2026-11-19"))
        assertEquals("skiff", decoded.wordCards.single().term)
    }

    @Test
    fun `state file is valid json after a write`() {
        val file = Files.createTempDirectory("pagelence-state").resolve("state.json").toFile()
        val store = tempStore(file)
        StateWordCardRepository(store).add(card())
        val text = file.readText()
        assertTrue(text.contains("\"schemaVersion\":2"))
        assertTrue(text.contains("\"deviceId\":\"device-test\""))
        assertNotNull(com.pagelence.core.content.PagelenceJson.parseToJsonElement(text))
        assertFalse(file.parentFile.listFiles()!!.any { it.name.endsWith(".tmp") })
    }

    @Test
    fun `clearing lookup history keeps a timestamp so a merge cannot bring it back`() {
        val file = Files.createTempDirectory("pagelence-lookup-clear").resolve("state.json").toFile()
        val store = tempStore(file)
        val repository = StateLookupHistoryRepository(store, now = { "2026-11-22T10:00:00Z" })
        repository.record(lookup(at = "2026-11-22T08:00:00Z"))
        repository.clear()

        assertEquals("2026-11-22T10:00:00Z", store.state().lookupHistoryClearedAt)
        val reopened = tempStore(file).state()
        assertTrue(reopened.lookupHistory.isEmpty())
        assertEquals("2026-11-22T10:00:00Z", reopened.lookupHistoryClearedAt)
    }

    @Test
    fun `preferences updates merge field by field instead of overwriting a stale copy`() {
        val file = Files.createTempDirectory("pagelence-prefs").resolve("state.json").toFile()
        val store = tempStore(file)
        val repository = StatePreferencesRepository(store)
        repository.update { it.copy(fontSize = com.pagelence.core.prefs.FontSize.LARGE) }
        repository.update { it.copy(lineSpacing = com.pagelence.core.prefs.LineSpacing.RELAXED) }

        val saved = tempStore(file).state().preferences
        assertEquals(com.pagelence.core.prefs.FontSize.LARGE, saved.fontSize)
        assertEquals(com.pagelence.core.prefs.LineSpacing.RELAXED, saved.lineSpacing)
    }

    @Test
    fun `backupNow captures the document before a destructive overwrite`() {
        val dir = Files.createTempDirectory("pagelence-state")
        val file = dir.resolve("state.json").toFile()
        val store = tempStore(file)
        StateWordCardRepository(store).add(card())
        val backup = dir.resolve("state.json.import.bak").toFile()
        backup.delete()

        assertTrue(store.backupNow())

        val backedUp = requireNotNull(ReadingStateCodec.decode(backup.readText())).state
        assertEquals("skiff", backedUp.wordCards.single().term)

        store.replace(store.state().copy(wordCards = emptyList()))
        assertTrue(store.state().wordCards.isEmpty())
        assertTrue(backup.isFile, "the pre-overwrite copy must survive the replace")
    }

    @Test
    fun `an overwrite import does not resurrect a book deleted by the import`() {
        val dir = Files.createTempDirectory("pagelence-import")
        val file = dir.resolve("state.json").toFile()
        val store = tempStore(file)
        StateProgressRepository(store).save(BookProgress(bookId = "kept", paragraphId = "p1"))
        StateProgressRepository(store).save(BookProgress(bookId = "gone", paragraphId = "p2"))

        // An overwrite import replaces the document with one that no longer has
        // the second book; the raw copy of the old file must not bring it back.
        store.replace(store.state().copy(books = mapOf("kept" to store.state().books.getValue("kept"))))

        assertTrue(store.state().books.containsKey("kept"))
        assertFalse(store.state().books.containsKey("gone"))

        val reopened = tempStore(file)
        assertTrue(reopened.state().books.containsKey("kept"))
        assertFalse(reopened.state().books.containsKey("gone"), "the deleted book must stay deleted")
        assertFalse(file.readText().contains("\"gone\""))
    }

    @Test
    fun `the import backup is separate from the startup backup and can be restored`() {
        val dir = Files.createTempDirectory("pagelence-import-backup")
        val file = dir.resolve("state.json").toFile()
        val store = tempStore(file)
        StateProgressRepository(store).save(
            BookProgress(bookId = "before", paragraphId = "p1", readUnitIds = listOf("u1")),
        )
        // A page turn that has not been folded into state.json yet.
        store.saveReaderPoint("before", "p2", ReaderPosition(unitId = "u1", textPage = 3))
        assertTrue(store.backupNow())

        store.replace(
            com.pagelence.core.progress.ReadingState(
                deviceId = "device-test",
                updatedAt = "2026-11-30T00:00:00Z",
                books = mapOf("after" to BookProgress(bookId = "after", paragraphId = "x")),
            ),
        )
        // A successful launch refreshes the startup backup, not the import one.
        tempStore(file)

        val importBackup = dir.resolve("state.json.import.bak").toFile()
        assertTrue(importBackup.isFile)
        assertEquals(
            "before",
            requireNotNull(ReadingStateCodec.decode(importBackup.readText())).state.books.keys.single(),
        )

        val recovered = tempStore(file)
        assertTrue(recovered.hasImportBackup())
        assertTrue(recovered.restoreImportBackup())
        assertEquals("before", recovered.state().books.keys.single())
        // The journal was part of the snapshot: the last page turn comes back too.
        assertEquals("p2", recovered.state().progress("before").paragraphId)
        assertEquals(3, recovered.state().progress("before").reader?.textPage)
    }
}

/** T151: position journal, unknown-field forwarding and one-time compaction. */
class ReadingStateStoreJournalTest {
    private fun tempStore(file: File, now: () -> String = { "2026-11-19T01:00:00Z" }) =
        ReadingStateStore(file, now = now, newDeviceId = { "device-test" })

    @Test
    fun `a page turn writes only the journal and survives a restart`() {
        val dir = Files.createTempDirectory("pagelence-journal")
        val file = dir.resolve("state.json").toFile()
        val store = tempStore(file)
        StateProgressRepository(store).save(
            BookProgress(bookId = "doctor-dolittle-1920", paragraphId = "chapter-01-p001"),
        )
        val before = file.readText()

        val position = ReaderPosition(unitId = "chapter-01-u01", textPage = 2, textProgress = 0.4f)
        store.saveReaderPoint("doctor-dolittle-1920", "chapter-01-p003", position)

        assertEquals(before, file.readText(), "state.json must not be rewritten on a page turn")
        assertTrue(dir.resolve("reader-position.json").toFile().isFile, "the position goes to the journal")

        val reopened = tempStore(file).state().progress("doctor-dolittle-1920")
        assertEquals("chapter-01-p003", reopened.paragraphId)
        assertEquals(position, reopened.reader)
    }

    @Test
    fun `a first page turn on a new book survives a restart`() {
        val dir = Files.createTempDirectory("pagelence-journal-new")
        val file = dir.resolve("state.json").toFile()
        // No full save yet: the journal is the only record of the new book.
        val store = tempStore(file)
        val position = ReaderPosition(unitId = "chapter-01-u01", textPage = 1)
        store.saveReaderPoint("doctor-dolittle-1920", "chapter-01-p002", position)

        val reopened = tempStore(file).state().progress("doctor-dolittle-1920")
        assertEquals("chapter-01-p002", reopened.paragraphId)
        assertEquals(position, reopened.reader)
        assertEquals("2026-11-19T01:00:00Z", reopened.lastReadAt, "the journal time becomes lastReadAt")
    }

    @Test
    fun `a page turn refreshes lastReadAt with the position time`() {
        val dir = Files.createTempDirectory("pagelence-journal-time")
        val file = dir.resolve("state.json").toFile()
        var clock = "2026-11-19T01:00:00Z"
        val store = ReadingStateStore(file, now = { clock }, newDeviceId = { "device-test" })
        StateProgressRepository(store).save(BookProgress(bookId = "b", paragraphId = "p1"))
        assertEquals("2026-11-19T01:00:00Z", store.state().progress("b").lastReadAt)

        clock = "2026-11-19T02:00:00Z"
        store.saveReaderPoint("b", "p2", ReaderPosition(unitId = "u1", textPage = 1))

        assertEquals("2026-11-19T02:00:00Z", store.state().progress("b").lastReadAt)
        assertEquals(
            "2026-11-19T02:00:00Z",
            tempStore(file).state().progress("b").lastReadAt,
        )
    }

    @Test
    fun `a full write folds the journal in and removes it`() {
        val dir = Files.createTempDirectory("pagelence-journal")
        val file = dir.resolve("state.json").toFile()
        val store = tempStore(file)
        StateProgressRepository(store).save(BookProgress(bookId = "b", paragraphId = "p1"))
        store.saveReaderPoint("b", "p2", ReaderPosition(unitId = "u1", textPage = 1))

        store.update { it.copy(wordCards = emptyList()) }

        assertFalse(dir.resolve("reader-position.json").toFile().exists(), "the document now has the position")
        assertTrue(file.readText().contains("\"p2\""), "the folded position is in state.json")
    }

    @Test
    fun `a journal older than the document does not move the position back`() {
        val dir = Files.createTempDirectory("pagelence-journal-stale")
        val file = dir.resolve("state.json").toFile()
        var clock = "2026-11-19T01:00:00Z"
        val store = ReadingStateStore(file, now = { clock }, newDeviceId = { "device-test" })
        StateProgressRepository(store).save(BookProgress(bookId = "b", paragraphId = "p1"))
        clock = "2026-11-19T02:00:00Z"
        store.saveReaderPoint("b", "p2", ReaderPosition(unitId = "u1", textPage = 1))
        // A full write (import, sync write-back, settings change) folds the
        // journal in and removes it; recreate a stale one for the test.
        store.update { it.copy(wordCards = emptyList()) }
        dir.resolve("reader-position.json").toFile().writeText(
            """{"bookId":"b","paragraphId":"old","position":{"unitId":"u1","textPage":0},"savedAt":"2026-11-19T00:30:00Z"}""",
        )

        val reopened = tempStore(file).state().progress("b")
        assertEquals("p2", reopened.paragraphId, "a stale journal must not win over the document")
        assertEquals(1, reopened.reader?.textPage)
    }

    @Test
    fun `a corrupt journal is ignored`() {
        val dir = Files.createTempDirectory("pagelence-journal")
        val file = dir.resolve("state.json").toFile()
        tempStore(file).let { store ->
            StateProgressRepository(store).save(BookProgress(bookId = "b", paragraphId = "p1"))
            dir.resolve("reader-position.json").toFile().writeText("{not json")
        }

        assertEquals("p1", tempStore(file).state().progress("b").paragraphId)
    }

    @Test
    fun `old tombstones and stale guide ids are compacted on load`() {
        val dir = Files.createTempDirectory("pagelence-compact")
        val file = dir.resolve("state.json").toFile()
        val old = WordCard(
            id = "old",
            bookId = "b",
            paragraphId = "p",
            hintId = "h",
            term = "old",
            lemma = "old",
            createdAt = "2020-01-01T00:00:00Z",
            updatedAt = "2020-01-01T00:00:00Z",
            deletedAt = "2020-01-01T00:00:00Z",
        )
        val live = old.copy(id = "live", term = "live", lemma = "live", deletedAt = null)
        val state = com.pagelence.core.progress.ReadingState(
            deviceId = "d",
            updatedAt = "2026-11-19T01:00:00Z",
            books = mapOf("b" to BookProgress(bookId = "b")),
            wordCards = listOf(old, live),
            preferences = Preferences(seenGuideUnits = listOf("b::u1", "gone::u1")),
        )
        file.writeText(ReadingStateCodec.encode(state))

        val loaded = tempStore(file).state()

        assertEquals(listOf("live"), loaded.wordCards.map { it.id })
        assertEquals(listOf("b::u1"), loaded.preferences.seenGuideUnits)
    }

    @Test
    fun `a newer document keeps unknown fields through a write`() {
        val dir = Files.createTempDirectory("pagelence-future")
        val file = dir.resolve("state.json").toFile()
        file.writeText(
            """{"schemaVersion":3,"deviceId":"d","updatedAt":"2026-11-19T01:00:00Z",""" +
                """"books":{"b":{"bookId":"b","paragraphId":"p1","bookmarks":["x"]}},""" +
                """"bookmarks":[{"id":"bm1"}]}""",
        )
        val store = tempStore(file)

        store.update { it.copy(deviceId = it.deviceId) }

        val written = file.readText()
        assertTrue(written.contains("\"schemaVersion\":3"), "the version is not downgraded")
        assertTrue(written.contains("bm1"), "top-level unknown fields survive")
        assertTrue(written.contains("bookmarks"), "nested unknown fields survive")
    }

    @Test
    fun `annotations survive a restart and removals keep a tombstone`() {
        val file = Files.createTempDirectory("pagelence-annotations").resolve("state.json").toFile()
        val first = StateAnnotationRepository(tempStore(file))
        val annotation = Annotation(
            id = AnnotationRules.idOf("book", "p1", 2, AnnotationKind.BOOKMARK),
            bookId = "book",
            unitId = "u1",
            paragraphId = "p1",
            sentenceNumber = 2,
            kind = AnnotationKind.BOOKMARK,
            quote = "A sentence.",
            createdAt = "2026-11-19T01:00:00Z",
            updatedAt = "2026-11-19T01:00:00Z",
        )
        first.upsert(annotation)

        val reopened = StateAnnotationRepository(tempStore(file))
        assertEquals(listOf(annotation), reopened.list("book"))
        assertTrue(reopened.remove(annotation.id, "2026-11-20T01:00:00Z"))
        assertFalse(reopened.remove(annotation.id, "2026-11-20T01:00:00Z"))
        assertTrue(reopened.list("book").isEmpty())
        assertEquals(1, reopened.list("book", includeDeleted = true).size)
        assertNotNull(reopened.get(annotation.id)?.deletedAt)

        // The tombstone is on disk, not only in memory.
        val third = StateAnnotationRepository(tempStore(file))
        assertTrue(third.list("book").isEmpty())
        assertEquals(1, third.list("book", includeDeleted = true).size)
    }
}
