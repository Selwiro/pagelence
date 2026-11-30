package com.pagelence.uim3.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.pagelence.core.prefs.FontSize
import com.pagelence.core.prefs.LineSpacing
import com.pagelence.core.prefs.PageMargin
import com.pagelence.core.prefs.ParagraphSpacing
import com.pagelence.core.prefs.ReaderLayout
import com.pagelence.core.prefs.ReadingFont
import com.pagelence.core.prefs.TapTurnZone
import com.pagelence.uim3.Strings
import com.pagelence.uim3.components.PageTopBar
import com.pagelence.uim3.components.PresetSlider
import com.pagelence.uim3.components.fontSizeOptions
import com.pagelence.uim3.components.SegmentedRow
import com.pagelence.uim3.model.SettingsUiState
import com.pagelence.uim3.theme.readingTextStyle

/**
 * 排版 (T168): the one place that edits the reading surface. A live sample sits
 * on top so size, face, spacing and margin are judged together, then four
 * equal-width segments change them in place. The settings home only links here.
 */
@Composable
fun TypographyScreen(
    strings: Strings,
    state: SettingsUiState,
    onBack: () -> Unit,
    onFontSize: (FontSize) -> Unit,
    onReadingFont: (ReadingFont) -> Unit,
    onLineSpacing: (LineSpacing) -> Unit,
    onParagraphSpacing: (ParagraphSpacing) -> Unit,
    onPageMargin: (PageMargin) -> Unit,
    onTapTurnZone: (TapTurnZone) -> Unit,
    onLeftHanded: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
) {
    Scaffold(
        modifier = modifier,
        topBar = { PageTopBar(title = strings.typography, onBack = onBack) },
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp),
        ) {
            Spacer(Modifier.height(4.dp))
            PreviewCard(strings, state)
            Spacer(Modifier.height(16.dp))
            // Six sizes do not fit six equal segments, so the size row uses
            // the same compact slider as the in-reader panel (T167).
            val fontOptions = fontSizeOptions(strings)
            val fontIndex = fontOptions.indexOfFirst { it.first == state.fontSize }
                .coerceAtLeast(0)
            PresetSlider(
                label = strings.fontSize,
                valueLabel = fontOptions[fontIndex].second,
                index = fontIndex,
                steps = fontOptions.lastIndex,
                onSelect = { onFontSize(fontOptions[it].first) },
                modifier = Modifier.padding(vertical = 8.dp),
            )
            SegmentedRow(
                label = strings.readingFont,
                options = listOf(
                    ReadingFont.SANS to strings.fontSans,
                    ReadingFont.SERIF to strings.fontSerif,
                ),
                selected = state.readingFont,
                onSelect = onReadingFont,
            )
            SegmentedRow(
                label = strings.lineSpacing,
                options = listOf(
                    LineSpacing.COMPACT to strings.lineSpacingCompact,
                    LineSpacing.NORMAL to strings.lineSpacingNormal,
                    LineSpacing.RELAXED to strings.lineSpacingRelaxed,
                ),
                selected = state.lineSpacing,
                onSelect = onLineSpacing,
            )
            SegmentedRow(
                label = strings.paragraphSpacing,
                options = listOf(
                    ParagraphSpacing.COMPACT to strings.lineSpacingCompact,
                    ParagraphSpacing.NORMAL to strings.lineSpacingNormal,
                    ParagraphSpacing.RELAXED to strings.lineSpacingRelaxed,
                ),
                selected = state.paragraphSpacing,
                onSelect = onParagraphSpacing,
            )
            SegmentedRow(
                label = strings.pageMargin,
                options = listOf(
                    PageMargin.NARROW to strings.pageMarginNarrow,
                    PageMargin.NORMAL to strings.pageMarginNormal,
                    PageMargin.WIDE to strings.pageMarginWide,
                ),
                selected = state.pageMargin,
                onSelect = onPageMargin,
            )
            // T183: blank-area tap zones only matter in paged reading.
            if (state.readerLayout != ReaderLayout.SCROLL) {
                SegmentedRow(
                    label = strings.tapTurnZone,
                    options = listOf(
                        TapTurnZone.OFF to strings.tapTurnZoneOff,
                        TapTurnZone.NARROW to strings.tapTurnZoneNarrow,
                        TapTurnZone.STANDARD to strings.tapTurnZoneStandard,
                        TapTurnZone.WIDE to strings.tapTurnZoneWide,
                    ),
                    selected = state.tapTurnZone,
                    onSelect = onTapTurnZone,
                )
                SegmentedRow(
                    label = strings.leftHanded,
                    options = listOf(
                        false to strings.leftHandedOff,
                        true to strings.leftHandedOn,
                    ),
                    selected = state.leftHanded,
                    onSelect = onLeftHanded,
                )
            }
            Spacer(Modifier.height(12.dp))
            Text(
                strings.typographyHint,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            if (state.readerLayout != ReaderLayout.SCROLL) {
                Spacer(Modifier.height(8.dp))
                Text(
                    strings.tapTurnHint,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Spacer(Modifier.height(28.dp))
        }
    }
}

@Composable
private fun PreviewCard(strings: Strings, state: SettingsUiState) {
    Surface(
        shape = MaterialTheme.shapes.large,
        color = MaterialTheme.colorScheme.surfaceContainer,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(horizontal = 12.dp, vertical = 16.dp)) {
            Text(
                strings.typographyPreview,
                style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.primary,
                modifier = Modifier.padding(start = 6.dp, bottom = 10.dp),
            )
            val margin = state.pageMargin.horizontalPadding()
            Column(Modifier.padding(horizontal = (margin - 12.dp).coerceAtLeast(0.dp))) {
                Text(
                    strings.typographySample,
                    style = readingTextStyle(state.fontSize, state.readingFont, state.lineSpacing),
                )
                HorizontalDivider(
                    color = MaterialTheme.colorScheme.outlineVariant,
                    modifier = Modifier.padding(vertical = 12.dp),
                )
                Text(
                    strings.typographySampleZh,
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}
