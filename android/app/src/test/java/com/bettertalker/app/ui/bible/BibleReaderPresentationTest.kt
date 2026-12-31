package com.bettertalker.app.ui.bible

import org.junit.Assert.assertEquals
import org.junit.Test

class BibleReaderPresentationTest {
    @Test
    fun tituloPreferePassagemRealDepoisRotuloDoAlvoDepoisLeitura() {
        assertEquals("Mateus 24:14", bibleReaderDisplayTitle("Mateus 24:14", "Mat. 24:14"))
        assertEquals("Mat. 24:14", bibleReaderDisplayTitle(null, "Mat. 24:14"))
        assertEquals("Mat. 24:14", bibleReaderDisplayTitle("  ", "Mat. 24:14"))
        assertEquals("Leitura", bibleReaderDisplayTitle(null, null))
        assertEquals("Leitura", bibleReaderDisplayTitle("", "  "))
    }
}
