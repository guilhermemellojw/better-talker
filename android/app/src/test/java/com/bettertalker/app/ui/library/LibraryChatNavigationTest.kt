package com.bettertalker.app.ui.library

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * BETA-UX/P17 — P16-D2 (fail-first).
 *
 * O ícone "Abrir conversa" precisa existir na Biblioteca e estar ligado a um
 * destino de navegação. Os testes host-only abaixo leem o código-fonte porque
 * a suíte JVM não infla Compose; nenhum dispositivo/ADB é usado.
 */
class LibraryChatNavigationTest {
    private fun source(relative: String): String {
        var dir: File? = File(".").absoluteFile
        while (dir != null) {
            val candidate = File(dir, "android/app/$relative")
            if (candidate.exists()) return candidate.readText()
            val direct = File(dir, relative)
            if (direct.exists()) return direct.readText()
            dir = dir.parentFile
        }
        error("fonte não encontrada: $relative")
    }

    private fun libraryScreen(): String =
        source("src/main/java/com/bettertalker/app/ui/library/LibraryScreen.kt")

    private fun mainActivity(): String =
        source("src/main/java/com/bettertalker/app/MainActivity.kt")

    @Test
    fun bibliotecaTemBotaoAbrirConversa() {
        val src = libraryScreen()
        assertTrue(
            "LibraryScreen deve declarar o callback onOpenChat",
            src.contains("onOpenChat: () -> Unit")
        )
        assertTrue(
            "TopAppBar deve conter IconButton(onClick = onOpenChat)",
            src.contains("IconButton(onClick = onOpenChat)")
        )
        assertTrue(
            "Acessibilidade deve preservar content-desc Abrir conversa",
            src.contains("contentDescription = \"Abrir conversa\"")
        )
    }

    @Test
    fun mainActivityLigaBotaoDaBiblioteca() {
        val src = mainActivity()
        val start = src.indexOf("composable(\n            Routes.LIBRARY")
        assertTrue("rota da Biblioteca não encontrada", start >= 0)
        val end = src.indexOf("composable(\n            Routes.MODEL", start)
        assertTrue("fim da rota da Biblioteca não encontrado", end > start)
        val block = src.substring(start, end)
        assertTrue(
            "MainActivity deve passar onOpenChat para LibraryScreen",
            block.contains("onOpenChat =")
        )
    }

    @Test
    fun navegacaoRepetidaNaoDuplicaDestino() {
        val src = mainActivity()
        val start = src.indexOf("composable(\n            Routes.LIBRARY")
        val end = src.indexOf("composable(\n            Routes.MODEL", start)
        val block = src.substring(start, end)
        assertTrue(
            "abertura repetida deve usar launchSingleTop",
            block.contains("launchSingleTop = true")
        )
    }

    @Test
    fun demaisCaminhosDeAberturaPermanecem() {
        val topBar = source(
            "src/main/java/com/bettertalker/app/ui/assistant/AssistantTopBar.kt")
        assertTrue(
            topBar.contains("IconButton(onClick = onOpenChat)")
        )
        val walkie = source(
            "src/main/java/com/bettertalker/app/ui/assistant/AssistantWalkieScreen.kt")
        assertTrue(walkie.contains("onOpenChat = onOpenChat"))
        val global = source(
            "src/main/java/com/bettertalker/app/ui/assistant/AssistantGlobalRoute.kt")
        assertTrue(global.contains("chatOpen = true"))
    }

    @Test
    fun estadoDaBibliotecaEBackSaoPreservados() {
        val src = libraryScreen()
        assertTrue(src.contains("onBack: () -> Unit"))
        assertTrue(src.contains("showBack: Boolean"))
        assertTrue(src.contains("linkNoteId: String?"))
        assertFalse(
            "não deve criar rota nova para o botão",
            src.contains("NavHost")
        )
    }
}
