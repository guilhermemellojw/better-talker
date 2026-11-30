package com.bettertalker.app.ui.hub

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.DeviceConfigurationOverride
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.FontScale
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertWidthIsAtLeast
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * P35-D1 / P36-A — no Palco em landscape os rótulos `Apresentar` e
 * `Trocar esboço` não podem ser aparados verticalmente: botões acessíveis
 * (≥48dp), rótulos completos, sem sobreposição, portrait preservado.
 */
@RunWith(AndroidJUnit4::class)
class HubCurrentNoteLandscapeTest {

    @get:Rule
    val composeRule = createComposeRule()

    @OptIn(ExperimentalTestApi::class)
    private fun renderCard(fontScale: Float = 1f, landscape: Boolean = true) {
        val size = if (landscape) DpSize(924.dp, 427.dp) else DpSize(427.dp, 924.dp)
        composeRule.setContent {
            DeviceConfigurationOverride(DeviceConfigurationOverride.FontScale(fontScale)) {
                MaterialTheme {
                    Box(Modifier.size(size)) {
                        HubCurrentNoteCard(
                            title = "QA-P8-6/P8-8 — S-34",
                            badge = "Discurso",
                            minutes = 10,
                            sectionsCount = 2,
                            status = "Mapa mental pronto",
                            statusOk = true,
                            detail = "Continuar da seção 2 · 01:41",
                            primaryLabel = "Apresentar",
                            onPrimary = {},
                            secondaryLabel = "Trocar esboço",
                            onSecondary = {},
                            onEditMap = {},
                        )
                    }
                }
            }
        }
    }

    private fun boundsOf(text: String, unmerged: Boolean) =
        composeRule.onNodeWithText(text, useUnmergedTree = unmerged).getBoundsInRoot()

    @Test
    fun landscapeRotulosCompletosEBotoesAcessiveis() {
        renderCard()
        composeRule.onNodeWithText("Apresentar").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        composeRule.onNodeWithText("Trocar esboço").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        composeRule.onNode(hasClickAction() and hasText("Apresentar")).assertWidthIsAtLeast(48.dp)
        composeRule.onNode(hasClickAction() and hasText("Trocar esboço")).assertWidthIsAtLeast(48.dp)
        assertLabelNotVerticallyClipped("Apresentar")
        assertLabelNotVerticallyClipped("Trocar esboço")
        assertNoOverlap("Apresentar", "Trocar esboço")
    }

    @Test
    fun portraitPreservado() {
        renderCard(landscape = false)
        composeRule.onNodeWithText("Apresentar").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        composeRule.onNodeWithText("Trocar esboço").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        assertLabelNotVerticallyClipped("Apresentar")
        assertLabelNotVerticallyClipped("Trocar esboço")
    }

    @Test
    fun escalaDeFonteAmpliadaNaoCorta() {
        renderCard(fontScale = 1.3f)
        composeRule.onNodeWithText("Apresentar").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        composeRule.onNodeWithText("Trocar esboço").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        assertLabelNotVerticallyClipped("Apresentar")
        assertLabelNotVerticallyClipped("Trocar esboço")
    }

    @Test
    fun controlesContinuamAcionaveis() {
        var present = false
        var swap = false
        val size = DpSize(924.dp, 427.dp)
        composeRule.setContent {
            MaterialTheme {
                Box(Modifier.size(size)) {
                    HubCurrentNoteCard(
                        title = "QA-P8-6/P8-8 — S-34",
                        badge = "Discurso",
                        minutes = 10,
                        sectionsCount = 2,
                        status = "Mapa mental pronto",
                        statusOk = true,
                        detail = null,
                        primaryLabel = "Apresentar",
                        onPrimary = { present = true },
                        secondaryLabel = "Trocar esboço",
                        onSecondary = { swap = true },
                        onEditMap = {},
                    )
                }
            }
        }
        composeRule.onNodeWithText("Apresentar").performClick()
        composeRule.onNodeWithText("Trocar esboço").performClick()
        assertTrue("Apresentar deve disparar onPrimary", present)
        assertTrue("Trocar esboço deve disparar onSecondary", swap)
    }

    private fun assertLabelNotVerticallyClipped(label: String) {
        val button = boundsOf(label, unmerged = false)
        val text = boundsOf(label, unmerged = true)
        println("P36A label=$label button=$button text=$text")
        assertTrue(
            "rótulo '$label' verticalmente aparado: text=$text button=$button",
            (text.bottom - text.top) >= 8.dp,
        )
        assertTrue(
            "rótulo '$label' fora dos limites do botão: text=$text button=$button",
            text.top >= button.top - 1.dp && text.bottom <= button.bottom + 1.dp,
        )
    }

    private fun assertNoOverlap(a: String, b: String) {
        val ra = boundsOf(a, unmerged = false)
        val rb = boundsOf(b, unmerged = false)
        assertTrue(
            "botões sobrepostos: $a=$ra $b=$rb",
            ra.right <= rb.left + 1.dp || rb.right <= ra.left + 1.dp ||
                ra.bottom <= rb.top + 1.dp || rb.bottom <= ra.top + 1.dp,
        )
    }
}
