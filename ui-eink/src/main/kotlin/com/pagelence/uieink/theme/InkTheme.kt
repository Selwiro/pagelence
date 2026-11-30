package com.pagelence.uieink.theme

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.pagelence.core.prefs.FontSize
import com.pagelence.presentation.eink.EinkLayoutRules
import com.pagelence.core.prefs.LineSpacing
import com.pagelence.core.prefs.PageMargin
import com.pagelence.core.prefs.ParagraphSpacing
import com.pagelence.core.prefs.Preferences

/**
 * 墨水屏调色板：纯白纸面 + 黑字 + 少量灰阶。
 *
 * **禁止黑底**（2026-11-22 用户明确要求）：任何面——按钮、表头、选中态、提示条——
 * 都保持白底黑字，强调只用「更粗的描边 + 更重的字重」，不用反色块。
 * 不提供深色模式；不用阴影；选中态不用浅色块，避免 16 级灰糊成一片。
 */
@Immutable
data class InkColors(
    val paper: Color = Color(0xFFFFFFFF),
    val ink: Color = Color(0xFF111111),
    val inkSecondary: Color = Color(0xFF3B3B3B),
    val inkMuted: Color = Color(0xFF6B6B6B),
    /** 1px 描边；比正文浅但比留白重，墨水屏上仍可辨。 */
    val rule: Color = Color(0xFF9C9C9C),
    /** 区块底色；只用在中性提示条与选中词上。 */
    val fill: Color = Color(0xFFECECEC),
    /** 划线标记的底色；比 [fill] 深一点，和「选中词」区分开。 */
    val markFill: Color = Color(0xFFD6D6D6),
) {
    companion object {
        val Light = InkColors()
    }
}

/**
 * 字号与行高。正文衬线 ≥18sp、行高 ≥1.6；界面文字无衬线加粗用于层级，
 * 不做小字号密排（墨水屏 14sp 以下容易发虚）。
 */
@Immutable
data class InkTypography(
    val display: TextStyle = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontSize = 24.sp,
        lineHeight = 34.sp,
        fontWeight = FontWeight.Bold,
    ),
    val title: TextStyle = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontSize = 20.sp,
        lineHeight = 28.sp,
        fontWeight = FontWeight.Bold,
    ),
    val ui: TextStyle = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontSize = 16.sp,
        lineHeight = 24.sp,
    ),
    val uiStrong: TextStyle = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontSize = 16.sp,
        lineHeight = 24.sp,
        fontWeight = FontWeight.Bold,
    ),
    val caption: TextStyle = TextStyle(
        fontFamily = FontFamily.SansSerif,
        fontSize = 14.sp,
        lineHeight = 20.sp,
    ),
    /** 正文：衬线 19sp / 行高 33sp，折合约 1.74 倍。 */
    val body: TextStyle = TextStyle(
        fontFamily = FontFamily.Serif,
        fontSize = 19.sp,
        lineHeight = 33.sp,
    ),
    /** 句译与注释：比正文小一号，仍 ≥16sp。 */
    val bodySmall: TextStyle = TextStyle(
        fontFamily = FontFamily.Serif,
        fontSize = 17.sp,
        lineHeight = 28.sp,
    ),
) {
    companion object {
        val Default = InkTypography()
    }
}

val LocalInkColors = staticCompositionLocalOf { InkColors.Light }
val LocalInkTypography = staticCompositionLocalOf { InkTypography.Default }

/**
 * 正文样式（T169）：字号与行距跟普通版共用 `preferences`，字体固定衬线。
 *
 * 墨屏把「正文衬线」当作品牌与阅读形态的一部分，所以普通版的字体切换
 * （无衬线/衬线）在墨屏不生效；字号与行距则与普通版同步。默认仍是
 * 19sp / 行高约 1.74，只有在读者改过设置后才变化。
 */
fun einkReadingStyle(preference: Preferences): TextStyle =
    einkReadingStyle(preference.fontSize, preference.lineSpacing)

/** 用字号与行距单独构造，供「排版」预览与阅读页共用。 */
fun einkReadingStyle(
    fontSize: FontSize,
    lineSpacing: LineSpacing = LineSpacing.NORMAL,
): TextStyle {
    val size = when (fontSize) {
        FontSize.XSMALL -> 15.sp
        FontSize.SMALL -> 17.sp
        FontSize.MEDIUM -> 19.sp
        FontSize.LARGE -> 22.sp
        FontSize.XLARGE -> 25.sp
        FontSize.XXLARGE -> 28.sp
    }
    val heightFactor = when (lineSpacing) {
        LineSpacing.COMPACT -> 1.50f
        LineSpacing.NORMAL -> 1.74f
        LineSpacing.RELAXED -> 2.00f
    }
    return TextStyle(
        fontFamily = FontFamily.Serif,
        fontSize = size,
        lineHeight = size * heightFactor,
        letterSpacing = 0.1.sp,
    )
}

/**
 * 页面左右留白：标题、列表行、设置行统一用这一个值，正文另有自己的三档。
 *
 * 10 英寸墨屏（约 906dp 宽）上 16dp 会贴边，24dp 经下面的界面缩放后约
 * 48px，和纸屏牌组一类阅读应用的页边距接近。
 */
val InkPagePadding: Dp = 24.dp

/** 正文左右留白：三档，默认 48dp（旧版 22dp 在 10 英寸屏上贴边）。 */
fun einkPageMargin(preference: Preferences): Dp = einkPageMargin(preference.pageMargin)

/** 三档左右留白；按 10 英寸屏重新取值，窄档也比旧默认宽。 */
fun einkPageMargin(margin: PageMargin): Dp = when (margin) {
    PageMargin.NARROW -> 32.dp
    PageMargin.NORMAL -> 48.dp
    PageMargin.WIDE -> 64.dp
}

/**
 * 段间距（T184）。墨屏字大、行距宽，档位比普通版再大一点；分页测量与渲染
 * 共用这个函数，换档后页数才与画面一致。
 */
fun einkParagraphSpacing(preference: Preferences): Dp = when (preference.paragraphSpacing) {
    ParagraphSpacing.COMPACT -> 20.dp
    ParagraphSpacing.NORMAL -> 28.dp
    ParagraphSpacing.RELAXED -> 40.dp
}

/**
 * 墨水屏界面缩放。
 *
 * 墨屏设备从 5 英寸到 10 英寸都用同一套 dp，固定字号在 10 英寸上会显得又小
 * 又贴边。这里按窗口宽度给一个整体缩放（5–6 英寸为 1.0，10 英寸约 1.5），
 * 用 `Density` 统一放大字号、行高、留白与点击区，而不是逐个改 sp/dp：布局宽度
 * 相应变窄，文字与控件相对屏幕自然变大。上限 1.5，避免小屏被误放大。
 */
@Composable
fun inkUiScale(): Float = EinkLayoutRules.uiScale(LocalConfiguration.current.screenWidthDp)

/** 主题只做取值与白底；不做转场、不做动画。 */
@Composable
fun InkTheme(content: @Composable () -> Unit) {
    val colors = InkColors.Light
    val base = LocalDensity.current
    val scale = inkUiScale()
    CompositionLocalProvider(
        LocalInkColors provides colors,
        LocalInkTypography provides InkTypography.Default,
        LocalDensity provides Density(base.density * scale, base.fontScale),
    ) {
        Box(Modifier.fillMaxSize().background(colors.paper)) { content() }
    }
}
