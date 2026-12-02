package com.bettertalker.app.domain.coach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SpeechCoachTest {

    private fun metrics(
        speechSec: Int = 60,
        sessionSec: Int = speechSec,
        spokenWords: Int = 130,
        wpm: Int = 130,
        coverage: Int = 90,
        missing: List<String> = emptyList(),
        fillers: Map<String, Int> = emptyMap(),
    ) = SpeechMetrics(
        speechDurationSec = speechSec,
        sessionDurationSec = sessionSec,
        spokenWords = spokenWords,
        wpm = wpm,
        coveragePercent = coverage,
        missingTerms = missing,
        fillerCounts = fillers,
    )

    @Test
    fun ritmoRapidoDaOrientacaoSimples() {
        val f = buildCoachFeedback(metrics(wpm = 160), targetMinutes = 1)
        assertTrue(f.improveWhat.any { it.contains("rápido") })
        assertTrue(f.howToImprove.any { it.contains("pausa curta") })
        assertTrue(f.nextPractice.contains("pausa curta"))
        assertFalse(f.improveWhat.any { it.contains("wpm", ignoreCase = true) })
    }

    @Test
    fun ritmoLentoDaOrientacaoSimples() {
        val f = buildCoachFeedback(metrics(wpm = 100), targetMinutes = 1)
        assertTrue(f.improveWhat.any { it.contains("devagar") })
        assertTrue(f.howToImprove.any { it.contains("conversa") || it.contains("confortável") })
        assertTrue(f.nextPractice.contains("conversa natural") || f.nextPractice.contains("ritmo"))
    }

    @Test
    fun tudoOkDaFeedbackPositivoEProximoPasso() {
        val f = buildCoachFeedback(metrics(), targetMinutes = 1)
        assertTrue(f.good.isNotEmpty())
        assertTrue(f.improveWhat.isEmpty())
        assertTrue(f.howToImprove.any { it.contains("Continue") || it.contains("equilibrados") })
        assertTrue(f.nextPractice.contains("Grave 1 minuto"))
    }

    @Test
    fun pausasNaoPenalizamORitmo() {
        val f = buildCoachFeedback(
            metrics(speechSec = 60, sessionSec = 120),
            targetMinutes = 1,
        )
        assertTrue(f.good.any { it.contains("pausas") })
        assertFalse(f.improveWhat.any { it.contains("devagar") })
    }

    @Test
    fun coberturaBaixaExplicaOQueFaltouESugereComoMelhorar() {
        val f = buildCoachFeedback(
            metrics(coverage = 50, missing = listOf("caminho", "estreito")),
            targetMinutes = 1,
        )
        assertTrue(f.improveWhat.any { it.contains("caminho") })
        assertTrue(f.howToImprove.any { it.contains("pontos principais") || it.contains("caminho") })
        assertTrue(f.nextPractice.contains("caminho"))
        assertFalse(f.improveWhat.any { it.contains("%") })
    }

    @Test
    fun muletasViramOrientacaoSemJulgamento() {
        val f = buildCoachFeedback(
            metrics(fillers = mapOf("né" to 3)),
            targetMinutes = 1,
        )
        assertTrue(f.improveWhat.any { it.contains("né") && it.contains("3") })
        assertTrue(f.howToImprove.any { it.contains("silêncio") || it.contains("pausa") })
        assertTrue(f.nextPractice.contains("né"))
    }

    @Test
    fun tempoLongoECurtoAjustamMetaComLinguagemSimples() {
        val long = buildCoachFeedback(metrics(speechSec = 340), targetMinutes = 5)
        assertTrue(long.improveWhat.any { it.contains("passou do tempo planejado") })
        assertTrue(long.howToImprove.any { it.contains("ideias principais") || it.contains("repetições") })

        val short = buildCoachFeedback(metrics(speechSec = 240), targetMinutes = 5)
        assertTrue(short.improveWhat.any { it.contains("mais curto") })
        assertTrue(short.howToImprove.any { it.contains("exemplo") || it.contains("ponto") })
    }

    @Test
    fun ensaioParcialNaoCobraCoberturaDoTextoCompleto() {
        val f = buildCoachFeedback(
            metrics(
                speechSec = 45,
                spokenWords = 80,
                wpm = 120,
                coverage = 5,
                missing = listOf("vida", "eterna"),
            ),
            targetMinutes = 32,
        )
        assertTrue(f.good.any { it.contains("parcial", ignoreCase = true) })
        assertFalse(f.improveWhat.any { it.contains("Faltou cobrir") || it.contains("não apareceu") })
        assertFalse(f.improveWhat.any { it.contains("mais curto que o tempo planejado") })
        assertTrue(f.nextPractice.contains("Continue do ponto") || f.nextPractice.contains("próximo trecho"))
    }

    @Test
    fun semFalaNaoInventaAvaliacao() {
        val f = buildCoachFeedback(
            metrics(spokenWords = 0, wpm = 0, coverage = 0),
            targetMinutes = 1,
        )
        assertTrue(f.improveWhat.any { it.contains("Não deu para entender") || it.contains("fala") })
        assertTrue(f.howToImprove.any { it.contains("microfone") || it.contains("silencioso") })
        assertTrue(f.nextPractice.contains("30 segundos"))
        assertFalse(f.improveWhat.any { it.contains("rápido") || it.contains("devagar") })
    }

    @Test
    fun capturaDe37PalavrasEm45sNaoViraDevagar() {
        // Caso real: 37 palavras / 45 s = 49 wpm; amostra não confiável.
        val f = buildCoachFeedback(
            metrics(speechSec = 45, spokenWords = 37, wpm = 49, coverage = 5),
            targetMinutes = 32,
        )
        assertTrue(f.improveWhat.any { it.contains("pouco") || it.contains("não dá para avaliar") })
        assertFalse(f.improveWhat.any { it.contains("devagar") })
        assertFalse(f.improveWhat.any { it.contains("cobriu") })
    }

    @Test
    fun amostraCurtaNaoDizQueEstaDevagar() {
        val f = buildCoachFeedback(
            metrics(spokenWords = 8, wpm = 40, coverage = 10),
            targetMinutes = 1,
        )
        assertTrue(f.improveWhat.any { it.contains("pouco") || it.contains("avaliar") })
        assertFalse(f.improveWhat.any { it.contains("devagar") })
    }

    @Test
    fun exercicioUsaTituloDaSegundaSecao() {
        val f = buildCoachFeedback(
            metrics(wpm = 160),
            targetMinutes = 1,
            sectionTitles = listOf("Introdução", "O caminho para a vida"),
        )
        assertTrue(f.nextPractice.contains("O caminho para a vida"))
    }

    @Test
    fun textoParaTtsTemOsQuatroBlocos() {
        val speech = coachFeedbackSpeech(buildCoachFeedback(metrics(), targetMinutes = 1))
        assertTrue(speech.contains("O que você fez bem"))
        assertTrue(speech.contains("O que pode melhorar") || speech.contains("Como melhorar"))
        assertTrue(speech.contains("Como melhorar"))
        assertTrue(speech.contains("O que praticar no próximo ensaio"))
    }

    @Test
    fun formatDuracaoHumana() {
        assertEquals("20 s", formatCoachDuration(20))
        assertEquals("1 min 20 s", formatCoachDuration(80))
    }

    @Test
    fun friendlyMetricLinesSemJargaoTecnicoQuandoConfiavel() {
        val lines = buildFriendlyMetricLines(metrics())
        assertTrue(lines.any { it.contains("Tempo falando") })
        assertTrue(lines.any { it.contains("Ritmo:") })
        assertTrue(lines.any { it.contains("Conteúdo:") })
        assertFalse(lines.any { it.contains("wpm", ignoreCase = true) })
        assertFalse(lines.any { it.contains("Cobertura do texto alvo") })
    }

    @Test
    fun friendlyMetricLinesNaoInventamQuandoNaoConfiavel() {
        val lines = buildFriendlyMetricLines(metrics(spokenWords = 5, wpm = 30, coverage = 10))
        assertTrue(lines.any { it.contains("não dá para avaliar ritmo e conteúdo com segurança") })
        assertFalse(lines.any { it.contains("Ritmo: bom") })
        assertFalse(lines.any { it.contains("Conteúdo: você cobriu") })
    }

    @Test
    fun ritmoNaoInfereFluenciaOuCompreensaoDoPublico() {
        val fast = buildCoachFeedback(metrics(wpm = 160), targetMinutes = 1)
        val slow = buildCoachFeedback(metrics(wpm = 100), targetMinutes = 1)
        val ok = buildCoachFeedback(metrics(wpm = 130), targetMinutes = 1)
        val allText = (fast.good + fast.improveWhat + fast.howToImprove + listOf(fast.nextPractice) +
            slow.good + slow.improveWhat + slow.howToImprove + listOf(slow.nextPractice) +
            ok.good + ok.improveWhat + ok.howToImprove + listOf(ok.nextPractice))
            .joinToString(" ")
        assertFalse(allText.contains("dá para entender"))
        assertFalse(allText.contains("Quem ouve pode perder"))
        assertFalse(allText.contains("ajudar a ser entendido"))
        assertFalse(allText.contains("fluente", ignoreCase = true))

        val summary = buildFriendlyMetricLines(metrics(wpm = 160)).joinToString(" ")
        assertFalse(summary.contains("dá para entender"))
    }

    @Test
    fun palavrasDeEnchimentoSaoApresentadasComoDetectadasNaTranscricao() {
        val semMuletas = buildCoachFeedback(metrics(fillers = emptyMap()), targetMinutes = 1)
        assertTrue(semMuletas.good.any { it.contains("transcrição não detectou", ignoreCase = true) })
        assertFalse(semMuletas.good.any { it.contains("Você não usou palavras de enchimento") })

        val comMuletas = buildCoachFeedback(metrics(fillers = mapOf("né" to 3)), targetMinutes = 1)
        assertTrue(comMuletas.improveWhat.any { it.contains("transcrição detectou", ignoreCase = true) })
        assertFalse(comMuletas.improveWhat.any { it.contains("Você repetiu") })

        val summarySem = buildFriendlyMetricLines(metrics(fillers = emptyMap())).joinToString(" ")
        assertTrue(summarySem.contains("detectadas na transcrição"))
        assertFalse(summarySem.contains("nenhuma percebida"))

        val summaryCom = buildFriendlyMetricLines(metrics(fillers = mapOf("né" to 2))).joinToString(" ")
        assertTrue(summaryCom.contains("detectadas na transcrição"))
    }

    @Test
    fun resumoAmigavelNaoPenalizaEnsaioParcial() {
        val partialMetrics = metrics(
            speechSec = 45,
            spokenWords = 80,
            wpm = 120,
            coverage = 5,
            missing = listOf("vida", "eterna"),
        )
        val lines = buildFriendlyMetricLines(partialMetrics, targetMinutes = 32)
        val text = lines.joinToString(" ")
        assertTrue(text.contains("ensaio parcial", ignoreCase = true))
        assertFalse(text.contains("faltou cobrir parte importante"))
        assertFalse(text.contains("Pontos que não apareceram"))
        assertFalse(text.contains("você cobriu parte do que planejou"))
    }

    @Test
    fun ausenciaDeMetaDeDuracaoNaoGeraPenalidadeDeTempo() {
        val semMetaCurto = buildCoachFeedback(
            metrics(speechSec = 30, spokenWords = 80, wpm = 120, coverage = 90),
            targetMinutes = 0,
        )
        assertFalse(semMetaCurto.improveWhat.any { it.contains("mais curto") || it.contains("passou do tempo") })
        assertFalse(semMetaCurto.nextPractice.contains("Continue do ponto"))

        val semMetaLongo = buildCoachFeedback(
            metrics(speechSec = 600, spokenWords = 900, wpm = 120, coverage = 90),
            targetMinutes = 0,
        )
        assertFalse(semMetaLongo.improveWhat.any { it.contains("passou do tempo") })
        assertFalse(semMetaLongo.howToImprove.any { it.contains("corte repetições") })
    }

    @Test
    fun criteriosDeCoberturaDuracaoEParcialPreservados() {
        val lowCoverage = buildCoachFeedback(
            metrics(coverage = 50, missing = listOf("caminho")),
            targetMinutes = 1,
        )
        assertTrue(lowCoverage.improveWhat.any { it.contains("caminho") })
        assertTrue(lowCoverage.howToImprove.isNotEmpty())

        val tooLong = buildCoachFeedback(metrics(speechSec = 340), targetMinutes = 5)
        assertTrue(tooLong.improveWhat.any { it.contains("passou do tempo planejado") })

        val tooShort = buildCoachFeedback(metrics(speechSec = 240), targetMinutes = 5)
        assertTrue(tooShort.improveWhat.any { it.contains("mais curto que o tempo planejado") })

        val partial = buildCoachFeedback(
            metrics(speechSec = 45, spokenWords = 80, wpm = 120, coverage = 5, missing = listOf("vida")),
            targetMinutes = 32,
        )
        assertTrue(partial.good.any { it.contains("parcial", ignoreCase = true) })
        assertTrue(partial.nextPractice.contains("Continue do ponto"))
    }

    @Test
    fun ritmoRapidoNaoInfereFluenciaSemTravar() {
        val f = buildCoachFeedback(metrics(wpm = 160), targetMinutes = 1)
        val allText = (f.good + f.improveWhat + f.howToImprove + listOf(f.nextPractice))
            .joinToString(" ")
        assertFalse(allText.contains("sem travar"))
        assertFalse(allText.contains("fluente", ignoreCase = true))
    }

    @Test
    fun coberturaUsaCriterioOriginalAbaixoDe80() {
        val at79 = buildCoachFeedback(
            metrics(coverage = 79, missing = listOf("ponto")),
            targetMinutes = 1,
        )
        assertTrue(at79.improveWhat.any { it.contains("ponto") || it.contains("planejou") })

        val at80 = buildCoachFeedback(
            metrics(coverage = 80),
            targetMinutes = 1,
        )
        assertFalse(at80.improveWhat.any { it.contains("Faltou mencionar") || it.contains("faltou parte") })
        assertTrue(at80.good.any { it.contains("boa parte do que tinha planejado") })
    }

    @Test
    fun parcialUsaCriterioOriginalAbaixoDaMetade() {
        // 5 min = 300s; metade = 150s. 149s é parcial, 150s não é.
        val belowHalf = buildCoachFeedback(
            metrics(speechSec = 149, spokenWords = 80, wpm = 120, coverage = 5, missing = listOf("vida")),
            targetMinutes = 5,
        )
        assertTrue(belowHalf.good.any { it.contains("parcial", ignoreCase = true) })
        assertFalse(belowHalf.improveWhat.any { it.contains("mais curto que o tempo planejado") })

        val atHalf = buildCoachFeedback(
            metrics(speechSec = 150, spokenWords = 80, wpm = 120, coverage = 90),
            targetMinutes = 5,
        )
        assertFalse(atHalf.good.any { it.contains("parcial", ignoreCase = true) })
    }

    @Test
    fun resumoAmigavelNaoMostraRitmoOuCoberturaValidosQuandoInsuficiente() {
        val lines = buildFriendlyMetricLines(metrics(spokenWords = 5, wpm = 30, coverage = 10))
        val text = lines.joinToString(" | ")
        assertTrue(text.contains("não dá para avaliar ritmo e conteúdo com segurança"))
        assertFalse(text.contains("Ritmo:"))
        assertFalse(text.contains("Conteúdo: você"))
        assertFalse(text.contains("Conteúdo: faltou"))
    }

    @Test
    fun duracaoDeFalaIndisponivelTemCompatibilidade() {
        val m = metrics(speechSec = 0, sessionSec = 60, spokenWords = 20, wpm = 0, coverage = 50)
        val lines = buildFriendlyMetricLines(m)
        assertTrue(lines.any { it.contains("Tempo falando: não disponível") })

        val f = buildCoachFeedback(m, targetMinutes = 1)
        assertTrue(f.improveWhat.any { it.contains("não ficou disponível") || it.contains("não dá para avaliar") })
        assertFalse(f.good.any { it.contains("0 s") && it.contains("praticar por") })
    }
}
