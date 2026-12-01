package com.pagelence.uieink.screens

import android.os.SystemClock
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.focusable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.nativeKeyCode
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.pagelence.core.prefs.FontSize
import com.pagelence.core.prefs.GuideMode
import com.pagelence.core.prefs.LineSpacing
import com.pagelence.core.prefs.PageMargin
import com.pagelence.core.prefs.ParagraphSpacing
import com.pagelence.core.prefs.TapTurnZone
import com.pagelence.core.progress.ReaderPhase
import com.pagelence.core.reading.SentencePage
import com.pagelence.presentation.eink.EinkAction
import com.pagelence.presentation.eink.EinkLayoutRules
import com.pagelence.presentation.eink.EinkResumeRules
import com.pagelence.presentation.eink.EinkKeyMap
import com.pagelence.presentation.eink.EinkRefreshRules
import com.pagelence.presentation.eink.EinkRefreshSettings
import com.pagelence.presentation.eink.EinkRefreshState
import com.pagelence.presentation.reader.ReaderFlow
import com.pagelence.presentation.reader.ReaderPage
import com.pagelence.presentation.reader.ReaderTapRules
import com.pagelence.presentation.text.WordBoundary
import com.pagelence.uim3.Strings
import com.pagelence.uim3.model.AnnotationUi
import com.pagelence.uim3.model.GrammarUi
import com.pagelence.uim3.model.ReaderUiState
import com.pagelence.uim3.model.SelectedWordUi
import com.pagelence.uim3.model.SentenceUi
import com.pagelence.uieink.components.InkButton
import com.pagelence.uieink.components.InkChoiceRow
import com.pagelence.uieink.components.InkDivider
import com.pagelence.uieink.components.InkPageFooter
import com.pagelence.uieink.components.InkText
import com.pagelence.uieink.components.InkTextButton
import com.pagelence.uieink.components.InkTopBar
import com.pagelence.uieink.theme.LocalInkColors
import com.pagelence.uieink.theme.LocalInkTypography
import com.pagelence.uieink.theme.einkPageMargin
import com.pagelence.uieink.theme.einkParagraphSpacing
import com.pagelence.uieink.theme.einkReadingStyle
import kotlin.math.roundToInt

/**
 * 墨水屏阅读页：导读 → 正文（翻页）→ 测验 → 语法，与普通版共用 [ReaderFlow]
 * 的页序和 `:core` 的分页器，但不含滚动阅读、动效、浮层与内联图标。
 *
 * 交互只有三种：左右（方向键/翻页键/音量键也算）翻页、点按按钮、返回键。
 * 正文左右留白里各有一条 22dp、整页高的翻页带；正文中间不拦截点击，留给下一
 * 增量的「点词」。
 */
@Composable
fun EinkReaderScreen(
    strings: Strings,
    state: ReaderUiState,
    onBack: () -> Unit,
    onPageChanged: (ReaderPhase, Int, Float, String?) -> Unit,
    onSelectOption: (questionIndex: Int, optionIndex: Int) -> Unit,
    onSubmitQuiz: () -> Unit,
    onNextUnit: () -> Unit,
    onPreviousUnit: () -> Unit,
    onFullRefresh: () -> Unit,
    onWordClick: (paragraphId: String, sentenceNumber: Int, spelling: String, start: Int, end: Int) -> Unit,
    onOpenSearch: () -> Unit,
    onToggleAllTranslations: () -> Unit,
    onToggleBookmark: (paragraphId: String, sentenceNumber: Int) -> Unit,
    onToggleHighlight: (paragraphId: String, sentenceNumber: Int) -> Unit,
    onSaveNote: (paragraphId: String, sentenceNumber: Int, note: String) -> Unit,
    onDeleteNote: (paragraphId: String, sentenceNumber: Int) -> Unit,
    onJumpHandled: () -> Unit,
    onOpenSettings: () -> Unit,
    onOpenUnit: (String) -> Unit,
    onOpenCards: () -> Unit,
    onOpenAnnotation: (AnnotationUi) -> Unit,
    onFontSize: (FontSize) -> Unit,
    onLineSpacing: (LineSpacing) -> Unit,
    onParagraphSpacing: (ParagraphSpacing) -> Unit,
    onPageMargin: (PageMargin) -> Unit,
    onTapTurnZone: (TapTurnZone) -> Unit,
    onLeftHanded: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    refreshSettings: EinkRefreshSettings = EinkRefreshSettings.Default,
) {
    val colors = LocalInkColors.current
    val typography = LocalInkTypography.current
    val guide = remember(state.unitId, state.preference.guideMode, state.introductionZh, state.introductionEn) {
        guideCopy(state)
    }
    val focusRequester = remember { FocusRequester() }
    var refreshState by remember(state.unitId) {
        mutableStateOf(EinkRefreshState.opened(SystemClock.elapsedRealtime()))
    }
    // 标记模式：开着时点句子进标注页，关着时点词查词。
    var markMode by remember(state.unitId) { mutableStateOf(false) }
    var actionTarget by remember(state.unitId) { mutableStateOf<Pair<String, Int>?>(null) }
    // 底部菜单与两个整页列表（T169）。都按单元重置，不跨单元残留。
    var dockVisible by remember(state.unitId) { mutableStateOf(false) }
    var settingsOpen by remember(state.unitId) { mutableStateOf(false) }
    var showToc by remember(state.unitId) { mutableStateOf(false) }
    var showAnnotations by remember(state.unitId) { mutableStateOf(false) }

    // 返回键先关覆盖层，再退出阅读；与普通版一致的分层顺序。
    BackHandler(enabled = dockVisible || settingsOpen || showToc || showAnnotations || actionTarget != null) {
        when {
            actionTarget != null -> actionTarget = null
            showAnnotations -> showAnnotations = false
            showToc -> showToc = false
            settingsOpen -> settingsOpen = false
            dockVisible -> dockVisible = false
        }
    }

    Box(modifier.fillMaxSize().background(colors.paper)) {
        Column(Modifier.fillMaxSize()) {
            InkTopBar(
                title = state.bookTitle,
                subtitle = "${state.chapterTitle} · ${state.unitTitle}",
                backLabel = strings.back,
                onBack = {
                    if (dockVisible || settingsOpen) {
                        dockVisible = false
                        settingsOpen = false
                    } else {
                        onBack()
                    }
                },
            )
            ReaderToolbar(
                strings = strings,
                markMode = markMode,
                showAllTranslations = state.preference.showAllTranslations,
                onSearch = {
                    dockVisible = false
                    onOpenSearch()
                },
                onToggleMarkMode = { markMode = !markMode; actionTarget = null },
                onToggleTranslations = onToggleAllTranslations,
            )
            Box(Modifier.weight(1f).fillMaxWidth()) {
                BoxWithConstraints(Modifier.fillMaxSize()) {
                    val density = LocalDensity.current
                    // 左右留白跟「页边距」设置走；默认仍是 22dp。
                    val margin = einkPageMargin(state.preference)
                    val horizontalPadding = with(density) { margin.roundToPx() }
                    val contentWidthPx = (constraints.maxWidth - horizontalPadding * 2).coerceAtLeast(1)
                    val textPages = rememberEinkTextPages(
                        state = state,
                        contentWidthPx = contentWidthPx,
                        pageHeightPx = constraints.maxHeight,
                        showAllTranslations = state.preference.showAllTranslations,
                    )
                    val pages = remember(
                        state.unitId,
                        textPages,
                        guide != null,
                        state.quiz.size,
                        state.grammar,
                        state.hasPreviousUnit,
                        state.hasNextUnit,
                    ) {
                        ReaderFlow.pages(state, textPages, guide != null, paged = true)
                    }
                    var cursor by remember(state.unitId) { mutableIntStateOf(initialCursor(state, pages)) }
                    // 改字号/行距/页边距会重新分页：记住正文页比例，重排后回到相近位置。
                    var textProgress by remember(state.unitId) { mutableStateOf(0f) }
                    var previousPageCount by remember(state.unitId) { mutableIntStateOf(pages.size) }
                    LaunchedEffect(pages.size, state.unitId) {
                        if (pages.size != previousPageCount) {
                            val textPages = pages.withIndex().filter { it.value is ReaderPage.Text }
                            if (textPages.isNotEmpty()) {
                                val target = (textProgress * (textPages.size - 1)).roundToInt()
                                cursor = textPages[target.coerceIn(textPages.indices)].index
                            }
                            previousPageCount = pages.size
                        }
                    }
                    LaunchedEffect(state.unitId) {
                        val decision = EinkRefreshRules.onUnitChange(
                            refreshState,
                            refreshSettings,
                            SystemClock.elapsedRealtime(),
                        )
                        refreshState = decision.state
                        if (decision.fullRefresh) onFullRefresh()
                    }
                    LaunchedEffect(cursor, pages.size, state.unitId) {
                        val page = pages.getOrNull(cursor) ?: return@LaunchedEffect
                        reportOf(page, pages)?.let { (phase, textPage, anchor) ->
                            onPageChanged(phase, textPage, 0f, anchor)
                        }
                        if (page is ReaderPage.Text) {
                            val index = pages.take(cursor).count { it is ReaderPage.Text }
                            val total = pages.count { it is ReaderPage.Text }
                            textProgress = if (total > 1) index.toFloat() / (total - 1) else 0f
                        }
                        val decision = EinkRefreshRules.onPageTurn(
                            refreshState,
                            refreshSettings,
                            SystemClock.elapsedRealtime(),
                        )
                        refreshState = decision.state
                        if (decision.fullRefresh) onFullRefresh()
                    }
                    // 搜索 / 笔记列表要求定位到某一句：与普通版同一口径，先按
                    // 「段 + 句序号」找到该句所在的正文页，找不到再退到只按段。
                    LaunchedEffect(state.jumpTarget?.token, pages.size) {
                        val target = state.jumpTarget ?: return@LaunchedEffect
                        val textPages = pages.withIndex().filter { it.value is ReaderPage.Text }
                        val paragraphIndex = state.paragraphs.indexOfFirst {
                            it.id == target.paragraphId
                        }
                        val sentenceIndex = state.paragraphs.getOrNull(paragraphIndex)
                            ?.sentences
                            ?.indexOfFirst { it.number == target.sentenceNumber }
                            ?: -1
                        val exact = if (sentenceIndex >= 0) {
                            textPages.firstOrNull { (_, page) ->
                                (page as ReaderPage.Text).page.chunks.any { chunk ->
                                    chunk.paragraphId == target.paragraphId &&
                                        sentenceIndex >= chunk.sentenceStart &&
                                        sentenceIndex < chunk.sentenceEndExclusive
                                }
                            }
                        } else {
                            null
                        }
                        // The paragraph may have moved across pages after a font
                        // change; landing on its first page is still better than
                        // leaving the reader where it was.
                        val hit = exact ?: textPages.firstOrNull { (_, page) ->
                            (page as ReaderPage.Text).page.chunks.any {
                                it.paragraphId == target.paragraphId
                            }
                        }
                        if (hit != null) cursor = hit.index
                        onJumpHandled()
                    }
                    LaunchedEffect(Unit) { focusRequester.requestFocus() }

                    val turnNext: () -> Unit = {
                        if (cursor < pages.lastIndex) cursor += 1 else onNextUnit()
                    }
                    val turnPrevious: () -> Unit = {
                        when {
                            cursor > 0 -> cursor -= 1
                            state.hasPreviousUnit -> onPreviousUnit()
                            else -> onBack()
                        }
                    }
                    val toggleDock: () -> Unit = {
                        dockVisible = !dockVisible
                        if (!dockVisible) settingsOpen = false
                    }
                    // T183: 正文留白分区。点到字仍是点词；只有留白进这里。
                    val pageWidthDp = maxWidth.value
                    fun routeBlankTap(pageX: Float) {
                        val xDp = with(density) { pageX.toDp().value }
                        when (
                            ReaderTapRules.zoneFor(
                                xDp = xDp,
                                pageWidthDp = pageWidthDp,
                                preset = state.preference.tapTurnZone,
                                leftHanded = state.preference.leftHanded,
                            )
                        ) {
                            ReaderTapRules.Zone.PREVIOUS ->
                                if (cursor > 0) turnPrevious() else toggleDock()

                            ReaderTapRules.Zone.NEXT ->
                                if (cursor < pages.lastIndex) turnNext() else toggleDock()

                            ReaderTapRules.Zone.MENU -> toggleDock()
                        }
                    }
                    Column(Modifier.fillMaxSize()) {
                        Box(
                            Modifier
                                .weight(1f)
                                .fillMaxWidth()
                                .padding(top = 10.dp, bottom = 4.dp)
                                .pointerInput(state.unitId, pages.size) {
                                    // 左右滑动翻页：与点按翻页带、实体键同一套动作。
                                    // 只认水平拖动，纵向滚动与点词不受影响。
                                    val threshold = 56.dp.toPx()
                                    var total = 0f
                                    detectHorizontalDragGestures(
                                        onDragStart = { total = 0f },
                                        onDragCancel = { total = 0f },
                                        onDragEnd = {
                                            when {
                                                total <= -threshold -> turnNext()
                                                total >= threshold -> turnPrevious()
                                            }
                                            total = 0f
                                        },
                                        onHorizontalDrag = { change, dragAmount ->
                                            total += dragAmount
                                            change.consume()
                                        },
                                    )
                                }
                                .focusRequester(focusRequester)
                                .focusable()
                                .onPreviewKeyEvent { event ->
                                    if (event.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                                    when (EinkKeyMap.action(event.key.nativeKeyCode)) {
                                        EinkAction.NEXT_PAGE -> { turnNext(); true }
                                        EinkAction.PREVIOUS_PAGE -> { turnPrevious(); true }
                                        EinkAction.BACK -> {
                                            if (dockVisible || settingsOpen) {
                                                dockVisible = false
                                                settingsOpen = false
                                            } else {
                                                onBack()
                                            }
                                            true
                                        }
                                        EinkAction.CONFIRM, EinkAction.NONE -> false
                                    }
                                },
                        ) {
                            val page = pages.getOrNull(cursor)
                            if (page == null) {
                                InkText(
                                    strings.loading,
                                    style = typography.ui,
                                    color = colors.inkMuted,
                                    modifier = Modifier.padding(16.dp),
                                )
                            } else {
                                when (page) {
                                    is ReaderPage.PreviousUnit -> BridgePage(
                                        label = strings.grammarPrevious,
                                        onOpen = onPreviousUnit,
                                    )
                                    is ReaderPage.Guide -> GuidePage(
                                        strings = strings,
                                        state = state,
                                        guide = guide,
                                        margin = margin,
                                        onBlankTap = toggleDock,
                                        onStart = {
                                            val first = pages.indexOfFirst { it is ReaderPage.Text }
                                            if (first >= 0) cursor = first
                                        },
                                    )
                                    is ReaderPage.Text -> TextPageView(
                                        strings = strings,
                                        state = state,
                                        page = page.page,
                                        margin = margin,
                                        onBlankTapAt = ::routeBlankTap,
                                        onWordClick = { paragraphId, sentenceNumber, spelling, start, end ->
                                            dockVisible = false
                                            actionTarget = null
                                            onWordClick(paragraphId, sentenceNumber, spelling, start, end)
                                        },
                                        markMode = markMode,
                                        onSentenceTap = { paragraphId, sentenceNumber ->
                                            actionTarget = paragraphId to sentenceNumber
                                        },
                                    )
                                    is ReaderPage.TextScroll -> TextPageView(
                                        strings = strings,
                                        state = state,
                                        page = textPages.firstOrNull(),
                                        margin = margin,
                                        onBlankTapAt = { toggleDock() },
                                        onWordClick = { paragraphId, sentenceNumber, spelling, start, end ->
                                            dockVisible = false
                                            onWordClick(paragraphId, sentenceNumber, spelling, start, end)
                                        },
                                        markMode = markMode,
                                        onSentenceTap = { paragraphId, sentenceNumber ->
                                            actionTarget = paragraphId to sentenceNumber
                                        },
                                    )
                                    is ReaderPage.Quiz -> QuizPageView(
                                        strings = strings,
                                        state = state,
                                        index = page.index,
                                        margin = margin,
                                        onSelect = onSelectOption,
                                        onSubmit = onSubmitQuiz,
                                        onNextUnit = onNextUnit,
                                        onBlankTap = toggleDock,
                                    )
                                    is ReaderPage.Grammar -> GrammarPageView(
                                        strings = strings,
                                        grammar = state.grammar,
                                        margin = margin,
                                        hasNextUnit = state.hasNextUnit,
                                        onNextUnit = onNextUnit,
                                        onBlankTap = toggleDock,
                                    )
                                    is ReaderPage.NextUnit -> BridgePage(
                                        label = strings.nextUnitGuide,
                                        onOpen = onNextUnit,
                                    )
                                }
                            }
                        }
                        InkPageFooter(
                            left = "${state.unitPosition} / ${state.unitCount}",
                            center = pageLabel(strings, pages.getOrNull(cursor), cursor, pages, state),
                            right = if (markMode) strings.markSentences else "←  →",
                        )
                    }
                }
                actionTarget?.let { (paragraphId, sentenceNumber) ->
                    val sentence = state.paragraphs
                        .firstOrNull { it.id == paragraphId }
                        ?.sentences
                        ?.firstOrNull { it.number == sentenceNumber }
                    if (sentence != null) {
                        Box(Modifier.fillMaxSize().background(colors.paper)) {
                            EinkSentenceActionsPage(
                                strings = strings,
                                quote = sentence.text,
                                mark = sentence.mark,
                                onToggleBookmark = { onToggleBookmark(paragraphId, sentenceNumber) },
                                onToggleHighlight = { onToggleHighlight(paragraphId, sentenceNumber) },
                                onSaveNote = { note -> onSaveNote(paragraphId, sentenceNumber, note) },
                                onDeleteNote = { onDeleteNote(paragraphId, sentenceNumber) },
                                onClose = { actionTarget = null },
                            )
                        }
                    }
                }
            }
        }

        if (dockVisible) {
            EinkReaderDock(
                strings = strings,
                preference = state.preference,
                annotationCount = state.annotations.size,
                cardsCount = state.cardsCount,
                settingsOpen = settingsOpen,
                onOpenToc = {
                    dockVisible = false
                    settingsOpen = false
                    showToc = true
                },
                onOpenAnnotations = {
                    dockVisible = false
                    settingsOpen = false
                    showAnnotations = true
                },
                onToggleSettings = { settingsOpen = !settingsOpen },
                onOpenCards = {
                    dockVisible = false
                    settingsOpen = false
                    onOpenCards()
                },
                onOpenSettings = {
                    dockVisible = false
                    settingsOpen = false
                    onOpenSettings()
                },
                onFontSize = onFontSize,
                onLineSpacing = onLineSpacing,
                onParagraphSpacing = onParagraphSpacing,
                onPageMargin = onPageMargin,
                onTapTurnZone = onTapTurnZone,
                onLeftHanded = onLeftHanded,
                modifier = Modifier.align(Alignment.BottomCenter),
            )
        }
        if (showToc) {
            EinkTocPage(
                strings = strings,
                toc = state.toc,
                onOpen = { unitId ->
                    showToc = false
                    onOpenUnit(unitId)
                },
                onBack = { showToc = false },
            )
        }
        if (showAnnotations) {
            EinkAnnotationListPage(
                strings = strings,
                bookTitle = state.bookTitle,
                annotations = state.annotations,
                onOpen = { annotation ->
                    showAnnotations = false
                    onOpenAnnotation(annotation)
                },
                onBack = { showAnnotations = false },
            )
        }
    }
}

/** 页脚页码：正文按页数、测验按题号，其余显示环节名。 */
private fun pageLabel(
    strings: Strings,
    page: ReaderPage?,
    cursor: Int,
    pages: List<ReaderPage>,
    state: ReaderUiState,
): String = when (page) {
    is ReaderPage.Text -> {
        val textIndex = pages.take(cursor).count { it is ReaderPage.Text }
        strings.pageText.format(textIndex + 1, pages.count { it is ReaderPage.Text })
    }
    ReaderPage.Guide -> strings.pageGuide
    is ReaderPage.Quiz -> strings.pageQuiz.format(page.index + 1, state.quiz.size)
    ReaderPage.Grammar -> strings.pageGrammar
    else -> ""
}

@Composable
private fun GuidePage(
    strings: Strings,
    state: ReaderUiState,
    guide: GuideCopy?,
    margin: Dp,
    onBlankTap: () -> Unit,
    onStart: () -> Unit,
) {
    val colors = LocalInkColors.current
    val typography = LocalInkTypography.current
    val interaction = remember { MutableInteractionSource() }
    Column(
        Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .clickable(interactionSource = interaction, indication = null, onClick = onBlankTap)
            .padding(horizontal = margin),
    ) {
        InkText(strings.readingGuide, style = typography.caption, color = colors.inkMuted)
        Spacer(Modifier.height(6.dp))
        InkText(state.unitTitle, style = typography.title)
        Spacer(Modifier.height(14.dp))
        guide?.zh?.let {
            InkText(it, style = typography.body)
            Spacer(Modifier.height(14.dp))
        }
        guide?.en?.let {
            InkText(it, style = typography.bodySmall, color = colors.inkSecondary)
            Spacer(Modifier.height(14.dp))
        }
        InkDivider()
        Spacer(Modifier.height(14.dp))
        InkButton(strings.startReading, onClick = onStart, primary = true)
        Spacer(Modifier.height(24.dp))
    }
}

@Composable
private fun TextPageView(
    strings: Strings,
    state: ReaderUiState,
    page: SentencePage?,
    margin: Dp,
    /** T183: blank tap at page x; the caller routes it into the bands or the menu. */
    onBlankTapAt: (pageX: Float) -> Unit,
    onWordClick: (String, Int, String, Int, Int) -> Unit,
    markMode: Boolean,
    onSentenceTap: (String, Int) -> Unit,
) {
    val typography = LocalInkTypography.current
    val colors = LocalInkColors.current
    val readingStyle = einkReadingStyle(state.preference)
    if (page == null) {
        InkText(
            strings.loading,
            style = typography.ui,
            color = colors.inkMuted,
            modifier = Modifier.padding(16.dp),
        )
        return
    }
    Box(Modifier.fillMaxSize()) {
        // T183: 点按落在留白上时按分区翻页或呼出菜单；句子与按钮先消费自己的
        // 点击。检测层在 margin 内边距之外，offset.x 就是页面坐标。拖动仍由
        // verticalScroll 处理。
        val marginPx = with(LocalDensity.current) { margin.toPx() }
        Column(
            Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .pointerInput(page, margin) {
                    detectTapGestures { offset -> onBlankTapAt(offset.x) }
                }
                .padding(horizontal = margin),
        ) {
            page.chunks.forEachIndexed { chunkIndex, chunk ->
                val paragraph = state.paragraphs.firstOrNull { it.id == chunk.paragraphId }
                    ?: return@forEachIndexed
                val sentenceCount = paragraph.sentences.size
                val start = chunk.sentenceStart.coerceIn(0, sentenceCount)
                val end = chunk.sentenceEndExclusive.coerceIn(start, sentenceCount)
                if (start == end) return@forEachIndexed
                paragraph.sentences.subList(start, end).forEachIndexed { index, sentence ->
                    // 段首留白与分页测量里的一致；页首不加段间距（T185），
                    // 段内句子之间 4dp。
                    val gap = when {
                        index > 0 -> 4.dp
                        chunkIndex == 0 -> 0.dp
                        else -> einkParagraphSpacing(state.preference)
                    }
                    if (gap > 0.dp) Spacer(Modifier.height(gap))
                    InkSentence(
                        sentence = sentence,
                        paragraphId = paragraph.id,
                        selected = state.selectedWord,
                        style = readingStyle,
                        onWordClick = onWordClick,
                        markMode = markMode,
                        onSentenceTap = onSentenceTap,
                        showTranslation = state.preference.showAllTranslations,
                        onBlankTapAt = onBlankTapAt,
                        textLeftPx = marginPx,
                    )
                }
            }
            Spacer(Modifier.height(24.dp))
        }
    }
}

/**
 * 一句正文：整句可点。
 *
 * - 普通模式：点哪查哪，选中词灰底高亮。
 * - 标记模式：点句子打开标注页（书签 / 划线 / 笔记）。
 * - 划线：整句浅灰底；书签：句首「▍」；笔记：句末「✎」。
 * - 「全部句译」打开时，句下跟一行中文。
 */
@Composable
private fun InkSentence(
    sentence: SentenceUi,
    paragraphId: String,
    selected: SelectedWordUi?,
    style: TextStyle,
    onWordClick: (String, Int, String, Int, Int) -> Unit,
    markMode: Boolean,
    onSentenceTap: (String, Int) -> Unit,
    showTranslation: Boolean,
    onBlankTapAt: (pageX: Float) -> Unit = {},
    textLeftPx: Float = 0f,
) {
    val colors = LocalInkColors.current
    var layout by remember(sentence.text) { mutableStateOf<TextLayoutResult?>(null) }
    val mark = sentence.mark
    val highlight = selected
        ?.takeIf { it.paragraphId == paragraphId && it.sentenceNumber == sentence.number }
    val prefix = if (mark?.bookmarked == true) "▍ " else ""
    val suffix = if (mark?.hasNote == true) "  ✎" else ""
    val text = remember(sentence.text, prefix, suffix, highlight?.start, highlight?.end, mark?.highlighted) {
        buildAnnotatedString {
            append(prefix)
            val start = length
            append(sentence.text)
            append(suffix)
            if (mark?.highlighted == true) {
                addStyle(SpanStyle(background = colors.markFill), start, start + sentence.text.length)
            }
            if (highlight != null && highlight.start in 0..highlight.end && highlight.end < sentence.text.length) {
                addStyle(
                    SpanStyle(background = colors.fill, fontWeight = FontWeight.SemiBold),
                    start + highlight.start,
                    start + highlight.end + 1,
                )
            }
        }
    }
    Column {
        BasicText(
            text = text,
            modifier = Modifier
                .fillMaxWidth()
                .pointerInput(sentence.text, markMode) {
                    detectTapGestures { offset ->
                        if (markMode) {
                            onSentenceTap(paragraphId, sentence.number)
                            return@detectTapGestures
                        }
                        val result = layout ?: return@detectTapGestures
                        val index = result.getOffsetForPosition(offset)
                        // T183: 只有落在字附近才算点词；行尾留白交给翻页分区。
                        if (!isNearGlyph(result, offset, 6.dp.toPx(), 6.dp.toPx())) {
                            onBlankTapAt(textLeftPx + offset.x)
                            return@detectTapGestures
                        }
                        WordBoundary.wordAt(sentence.text, index)?.let { hit ->
                            onWordClick(paragraphId, sentence.number, hit.text, hit.start, hit.end)
                        }
                    }
                },
            style = style.merge(TextStyle(color = colors.ink)),
            onTextLayout = { layout = it },
        )
        val zh = sentence.zh
        if (showTranslation && !zh.isNullOrBlank()) {
            InkText(
                zh,
                style = style.copy(
                    fontSize = style.fontSize * 0.9f,
                    lineHeight = style.lineHeight * 0.9f,
                ),
                color = colors.inkSecondary,
            )
        }
    }
}

/** 阅读页工具条：搜索、标记模式、全部句译。 */
@Composable
private fun ReaderToolbar(
    strings: Strings,
    markMode: Boolean,
    showAllTranslations: Boolean,
    onSearch: () -> Unit,
    onToggleMarkMode: () -> Unit,
    onToggleTranslations: () -> Unit,
) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp)) {
        InkTextButton(strings.inBookSearch, onClick = onSearch)
        InkTextButton(
            label = (if (markMode) "■ " else "□ ") + strings.markSentences,
            onClick = onToggleMarkMode,
        )
        InkTextButton(
            label = if (showAllTranslations) strings.hideAllTranslations else strings.showAllTranslations,
            onClick = onToggleTranslations,
        )
    }
    InkDivider()
}

@Composable
private fun QuizPageView(
    strings: Strings,
    state: ReaderUiState,
    index: Int,
    margin: Dp,
    onSelect: (Int, Int) -> Unit,
    onSubmit: () -> Unit,
    onNextUnit: () -> Unit,
    onBlankTap: () -> Unit,
) {
    val colors = LocalInkColors.current
    val typography = LocalInkTypography.current
    val question = state.quiz.getOrNull(index) ?: return
    val submitted = state.quizSubmitted
    val allAnswered = state.quiz.all { it.selected != null }
    val isLastQuiz = index == state.quiz.lastIndex
    val interaction = remember { MutableInteractionSource() }
    Column(
        Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .clickable(interactionSource = interaction, indication = null, onClick = onBlankTap)
            .padding(horizontal = margin),
    ) {
        InkText(
            strings.pageQuiz.format(index + 1, state.quiz.size),
            style = typography.caption,
            color = colors.inkMuted,
        )
        Spacer(Modifier.height(8.dp))
        InkText("${index + 1}. ${question.question}", style = typography.uiStrong)
        Spacer(Modifier.height(12.dp))
        question.options.forEachIndexed { optionIndex, option ->
            val selected = question.selected == optionIndex
            InkChoiceRow(
                index = optionIndex,
                label = option,
                selected = selected,
                revealed = submitted && (selected || optionIndex == question.correct),
                correct = optionIndex == question.correct,
                enabled = !submitted,
                onClick = { onSelect(index, optionIndex) },
            )
        }
        if (submitted) {
            question.feedback?.let {
                Spacer(Modifier.height(10.dp))
                InkText(it, style = typography.bodySmall, color = colors.inkSecondary)
            }
            if (isLastQuiz) {
                Spacer(Modifier.height(14.dp))
                InkDivider()
                Spacer(Modifier.height(10.dp))
                InkText(
                    strings.quizScore.format(state.quizScore, state.quiz.size),
                    style = typography.uiStrong,
                )
                Spacer(Modifier.height(12.dp))
                InkButton(
                    label = if (state.hasNextUnit) strings.nextUnit else strings.finishBook,
                    onClick = onNextUnit,
                    primary = true,
                )
            }
        } else if (allAnswered) {
            Spacer(Modifier.height(14.dp))
            InkButton(strings.quizSubmit, onClick = onSubmit, primary = true)
        }
        Spacer(Modifier.height(24.dp))
    }
}

@Composable
private fun GrammarPageView(
    strings: Strings,
    grammar: GrammarUi?,
    margin: Dp,
    hasNextUnit: Boolean,
    onNextUnit: () -> Unit,
    onBlankTap: () -> Unit,
) {
    val colors = LocalInkColors.current
    val typography = LocalInkTypography.current
    if (grammar == null) return
    val interaction = remember { MutableInteractionSource() }
    Column(
        Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .clickable(interactionSource = interaction, indication = null, onClick = onBlankTap)
            .padding(horizontal = margin),
    ) {
        InkText(strings.grammar, style = typography.caption, color = colors.inkMuted)
        Spacer(Modifier.height(6.dp))
        grammar.pointName?.let {
            InkText(it, style = typography.title)
            Spacer(Modifier.height(10.dp))
        }
        InkText(grammar.excerpt, style = typography.body)
        Spacer(Modifier.height(14.dp))
        InkDivider()
        Spacer(Modifier.height(12.dp))
        grammar.explain?.let {
            InkText(strings.grammarExplain, style = typography.uiStrong)
            InkText(it, style = typography.bodySmall, color = colors.inkSecondary)
            Spacer(Modifier.height(10.dp))
        }
        grammar.form?.let {
            InkText(strings.grammarForm, style = typography.uiStrong)
            InkText(it, style = typography.bodySmall, color = colors.inkSecondary)
            Spacer(Modifier.height(10.dp))
        }
        grammar.focus?.let {
            InkText(strings.grammarFocus, style = typography.uiStrong)
            InkText(it, style = typography.bodySmall, color = colors.inkSecondary)
            Spacer(Modifier.height(10.dp))
        }
        if (grammar.pitfalls.isNotEmpty()) {
            InkText(strings.grammarPitfalls, style = typography.uiStrong)
            grammar.pitfalls.forEach {
                InkText("· $it", style = typography.bodySmall, color = colors.inkSecondary)
            }
            Spacer(Modifier.height(10.dp))
        }
        if (grammar.extraPoints.isNotEmpty()) {
            InkText(strings.grammarAlsoUses, style = typography.uiStrong)
            grammar.extraPoints.forEach {
                InkText("· ${it.name}", style = typography.bodySmall, color = colors.inkSecondary)
            }
            Spacer(Modifier.height(10.dp))
        }
        Spacer(Modifier.height(14.dp))
        InkDivider()
        Spacer(Modifier.height(12.dp))
        InkButton(
            label = if (hasNextUnit) strings.nextUnit else strings.finishBook,
            onClick = onNextUnit,
            primary = true,
        )
        Spacer(Modifier.height(24.dp))
    }
}

@Composable
private fun BridgePage(label: String, onOpen: () -> Unit) {
    val typography = LocalInkTypography.current
    Column(
        Modifier.fillMaxSize(),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        InkText(label, style = typography.title)
        Spacer(Modifier.height(16.dp))
        InkButton(label, onClick = onOpen, primary = true)
    }
}

private data class GuideCopy(val zh: String?, val en: String?) {
    val isEmpty: Boolean get() = zh.isNullOrBlank() && en.isNullOrBlank()
}

private fun guideCopy(state: ReaderUiState): GuideCopy? = when (state.preference.guideMode) {
    GuideMode.BILINGUAL -> GuideCopy(state.introductionZh, state.introductionEn)
    GuideMode.EN -> GuideCopy(null, state.introductionEn ?: state.introductionZh)
    GuideMode.IMMERSIVE -> null
}?.takeUnless { it.isEmpty }

private fun initialCursor(state: ReaderUiState, pages: List<ReaderPage>): Int {
    val firstText = pages.indexOfFirst { it is ReaderPage.Text }
    val firstQuiz = pages.indexOfFirst { it is ReaderPage.Quiz }
    val grammar = pages.indexOfFirst { it is ReaderPage.Grammar }
    val target = when (state.resumePhase) {
        ReaderPhase.GUIDE -> pages.indexOfFirst { it is ReaderPage.Guide }
        // A stored text page number came from another screen size: clamp it to
        // the text pages, otherwise a smaller e-ink screen resumed inside the
        // quiz or grammar page. The paragraph anchor is preferred when present.
        ReaderPhase.TEXT -> if (firstText < 0) {
            0
        } else {
            val textCount = pages.count { it is ReaderPage.Text }
            firstText + EinkResumeRules.textPage(state.resumeTextPage, textCount)
        }
        ReaderPhase.QUIZ -> if (firstQuiz < 0) 0 else firstQuiz
        ReaderPhase.GRAMMAR -> if (grammar < 0) 0 else grammar
    }
    return target.coerceIn(0, pages.lastIndex.coerceAtLeast(0))
}

private fun reportOf(page: ReaderPage, pages: List<ReaderPage>): Triple<ReaderPhase, Int, String?>? = when (page) {
    is ReaderPage.Text -> Triple(
        ReaderPhase.TEXT,
        pages.takeWhile { it !== page }.count { it is ReaderPage.Text },
        page.page.anchorParagraphId,
    )
    is ReaderPage.Guide -> Triple(ReaderPhase.GUIDE, 0, null)
    is ReaderPage.Quiz -> Triple(ReaderPhase.QUIZ, 0, null)
    is ReaderPage.Grammar -> Triple(ReaderPhase.GRAMMAR, 0, null)
    is ReaderPage.TextScroll -> Triple(ReaderPhase.TEXT, 0, null)
    is ReaderPage.PreviousUnit, is ReaderPage.NextUnit -> null
}

/**
 * T183: whether a tap lands on (or within a thumb of) a glyph. Same tolerance
 * as the phone shell's `isNearGlyph`; blank areas route into the page-turn
 * bands instead of looking up the nearest word.
 */
private fun isNearGlyph(
    layout: TextLayoutResult,
    offset: Offset,
    slopX: Float,
    slopY: Float,
): Boolean {
    val length = layout.layoutInput.text.length
    if (length == 0) return false
    val index = layout.getOffsetForPosition(offset).coerceIn(0, length - 1)
    val box = layout.getBoundingBox(index)
    return offset.x >= box.left - slopX &&
        offset.x <= box.right + slopX &&
        offset.y >= box.top - slopY &&
        offset.y <= box.bottom + slopY
}
