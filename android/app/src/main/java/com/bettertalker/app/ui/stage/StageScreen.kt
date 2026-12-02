package com.bettertalker.app.ui.stage

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.bettertalker.app.domain.coach.buildFriendlyMetricLines
import com.bettertalker.app.ui.components.NoteImageStrip
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat

/**
 * Ensaio v1 — leitor de tribuna em tela cheia: fundo escuro de alto
 * contraste, texto agregado com fonte ajustável, cronômetro global (com meta
 * e cores) e barra de controles fixa. `keepScreenOn` enquanto a tela vive.
 *
 * Toque no relógio pausa/retoma. Os controles não somem sozinhos.
 */
internal val StageBg = Color(0xFF030712)
internal val StageFg = Color(0xFFF8FAFC)
internal val StageDim = Color(0xFF94A3B8)
internal val StageAccent = Color(0xFFF59E0B)

/** Cores dos papéis — fundo escuro (Ensaio) e fundo claro (Tribuna). */
private val StageSpeakerColorsDark = listOf(
    StageAccent,        // 1º papel — âmbar (cor primária do palco)
    Color(0xFF5EEAD4),  // 2º papel — teal
    Color(0xFFC4B5FD),  // 3º+ — violeta
)
private val StageSpeakerColorsLight = listOf(
    Color(0xFFB45309),  // âmbar escuro (contraste sobre fundo claro)
    Color(0xFF0F766E),  // teal escuro
    Color(0xFF6D28D9),  // violeta escuro
)

/**
 * Cores dos papéis reusadas pela Tribuna (roteiro de demos).
 * [dark] = fundo escuro (Ensaio sempre; Tribuna conforme o tema).
 */
internal fun stageSpeakerColor(index: Int, dark: Boolean = true): Color {
    val list = if (dark) StageSpeakerColorsDark else StageSpeakerColorsLight
    return list[index.coerceAtLeast(0) % list.size]
}
private val StageGreen = Color(0xFF22C55E)
private val StageAmber = Color(0xFFF59E0B)
private val StageRed = Color(0xFFEF4444)

/** Cor do relógio pelo estado da meta. Puro/testável. */
fun stageTimerColor(state: StageTimerState): Color = when (state) {
    StageTimerState.IDLE -> StageFg
    StageTimerState.GREEN -> StageGreen
    StageTimerState.AMBER -> StageAmber
    StageTimerState.RED -> StageRed
}

@Composable
fun StageScreen(vm: StageViewModel, onBack: () -> Unit) {
    val ctx = LocalContext.current
    val view = LocalView.current
    val title by vm.title.collectAsState()
    val content by vm.content.collectAsState()
    val turns by vm.turns.collectAsState()
    val images by vm.images.collectAsState()
    val duoRole by vm.duoRole.collectAsState()
    val totalMinutes by vm.totalMinutes.collectAsState()
    val elapsed by vm.elapsed.collectAsState()
    val running by vm.timerRunning.collectAsState()
    val fontSp by vm.fontSp.collectAsState()
    val speaking by vm.ttsSpeaking.collectAsState()
    val speechReady by vm.ttsReady.collectAsState()
    val analysisState by vm.analysisState.collectAsState()
    val analysisElapsed by vm.analysisElapsed.collectAsState()
    val prepReady by vm.prepReady.collectAsState()
    val trainingStarted by vm.trainingStarted.collectAsState()
    val prep by vm.prep.collectAsState()
    val prepSections by vm.trainingSections.collectAsState()
    val hasTrainingText by vm.hasTrainingText.collectAsState()
    val analysisAvailable by vm.analysisAvailable.collectAsState()
    val scopeLabel by vm.scopeLabel.collectAsState()
    val readingGate by vm.readingGate.collectAsState()
    val prepareCountdown by vm.prepareCountdown.collectAsState()
    val micWarning by vm.micWarning.collectAsState()
    val scroll = rememberScrollState()
    var micDenied by remember { mutableStateOf(false) }
    var pendingInitialAnalysis by remember { mutableStateOf(false) }
    val micPermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            micDenied = false
            vm.startAnalysis()
        } else {
            micDenied = true
            if (pendingInitialAnalysis) vm.onMicDenied()
        }
        pendingInitialAnalysis = false
    }
    fun requestAnalysis() {
        if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            vm.startAnalysis()
        } else {
            // Se o countdown está ativo, negar a permissão precisa liberar a
            // leitura/timer (onMicDenied); no toque manual não há gate.
            pendingInitialAnalysis = vm.readingGate.value
            micPermission.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    // Tela cheia imersiva + tela sempre acesa enquanto o palco está aberto.
    DisposableEffect(Unit) {
        val window = (ctx as? Activity)?.window
        val controller = window?.let { WindowInsetsControllerCompat(it, view) }
        controller?.systemBarsBehavior =
            WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        controller?.hide(WindowInsetsCompat.Type.systemBars())
        view.keepScreenOn = true
        onDispose {
            controller?.show(WindowInsetsCompat.Type.systemBars())
            view.keepScreenOn = false
            // T2: sair do palco para o ensaio em voz alta.
            vm.stopSpeech()
            // T3-A: microfone nunca fica aberto fora da tela.
            vm.dismissAnalysis()
        }
    }

    if (!trainingStarted) {
        TrainingPrepScreen(
            noteTitle = title,
            sections = prepSections,
            prep = prep,
            analysisAvailable = analysisAvailable,
            hasText = hasTrainingText,
            ready = prepReady,
            onPrepChange = vm::updatePrep,
            onStart = { chosen ->
                vm.startTraining(chosen)
                // "Com análise" abre o microfone junto do Começar treino
                // (a permissão é pedida aqui; negada, o timer continua).
                if (vm.prep.value.mode == TrainMode.ANALYSIS) {
                    requestAnalysis()
                }
            },
            onBack = onBack,
        )
        return
    }

    // v2.7.2 (Sessão 2): controles fixos — sem auto-hide de 3s e sem
    // toque para esconder. O Ensaio precisa do timer/controles à mão.
    val timerState = stageTimerState(elapsed, totalMinutes)

    Box(
        Modifier
            .fillMaxSize()
            .background(StageBg)
    ) {
        // Texto do discurso (rolagem manual; fonte ajustável).
        Column(
            Modifier
                .fillMaxSize()
                .verticalScroll(scroll)
                .windowInsetsPadding(WindowInsets.displayCutout)
                .padding(horizontal = 22.dp, vertical = 96.dp)
        ) {
            if (title.isNotBlank()) {
                Text(
                    title,
                    color = StageDim,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.Medium,
                )
            }
            if (scopeLabel.isNotBlank()) {
                Text(
                    scopeLabel,
                    color = StageAccent.copy(alpha = 0.85f),
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Medium,
                    maxLines = 2,
                )
            }
            if (title.isNotBlank() || scopeLabel.isNotBlank()) {
                Spacer(Modifier.height(18.dp))
            }
            // v4.2: imagens da seção/nota no TOPO; miniatura + legenda.
            // Toque abre em tela cheia — nada aparece sozinho durante o treino.
            if (images.isNotEmpty()) {
                NoteImageStrip(
                    images = images,
                    thumbSizeDp = 68,
                    captionColor = StageDim,
                )
                Spacer(Modifier.height(18.dp))
            }
            if (turns.isEmpty()) {
                Text(
                    content.ifBlank { "Esta nota ainda não tem texto para o treino." },
                    color = StageFg,
                    fontSize = fontSp.sp,
                    lineHeight = (fontSp * 1.6).sp,
                    fontWeight = FontWeight.Medium,
                )
            } else {
                // Modo Teleprompter: turnos com papel destacado; "Modo Dupla"
                // escurece as falas que não são do papel selecionado.
                val speakers = turns.map { it.speaker }.distinct()
                Column(verticalArrangement = Arrangement.spacedBy((fontSp * 0.7f).dp)) {
                    turns.forEach { turn ->
                        val dimmed = duoRole != null && !turn.speaker.equals(duoRole, true)
                        val accent = if (dimmed) StageDim else stageSpeakerColor(speakers.indexOf(turn.speaker))
                        Text(
                            buildAnnotatedString {
                                withStyle(SpanStyle(color = accent, fontWeight = FontWeight.Bold)) {
                                    append("${turn.speaker}: ")
                                }
                                withStyle(SpanStyle(color = if (dimmed) StageDim else StageFg)) {
                                    append(turn.text)
                                }
                            },
                            fontSize = fontSp.sp,
                            lineHeight = (fontSp * 1.6).sp,
                            fontWeight = FontWeight.Medium,
                        )
                    }
                }
            }
            Spacer(Modifier.height(120.dp))
        }

        // Controles fixos no topo.
        Box(Modifier.align(Alignment.TopCenter)) {
            StageControlBar(
                elapsed = elapsed,
                totalMinutes = totalMinutes,
                running = running,
                timerState = timerState,
                timerEnabled = prep.timerEnabled,
                onToggleTimer = vm::toggleTimer,
                fontSp = fontSp,
                onFontDelta = vm::bumpFont,
                speaking = speaking,
                speechReady = speechReady && !isAnalysisActive(analysisState),
                onToggleSpeech = vm::toggleSpeech,
                readingMode = prep.mode == TrainMode.READING,
                analysisAvailable = analysisAvailable,
                analysisActive = isAnalysisActive(analysisState),
                onStartAnalysis = { requestAnalysis() },
                onExit = onBack,
            )
        }

        // T3-A: barra de controle da análise (iniciar → pausar → retomar → parar).
        val localStt by vm.localSttActive.collectAsState()
        StageAnalysisBanner(
            state = analysisState,
            elapsedSec = analysisElapsed,
            onPause = vm::pauseAnalysis,
            onResume = vm::resumeAnalysis,
            onStop = vm::stopAnalysis,
            localStt = localStt,
            modifier = Modifier
                .align(Alignment.TopCenter)
                .padding(top = 84.dp, start = 12.dp, end = 12.dp),
        )
        if (micDenied) {
            MicDeniedBanner(
                onRetry = { micPermission.launch(Manifest.permission.RECORD_AUDIO) },
                onDismiss = { micDenied = false },
                modifier = Modifier
                    .align(Alignment.BottomStart)
                    .padding(start = 16.dp, bottom = 36.dp),
            )
        }

        // Modo Teleprompter: chip do "Modo Dupla" (papel em destaque; escurece
        // as falas do outro) — no rodapé para não lotar a barra de cima.
        if (turns.size >= 2) {
            Surface(
                color = Color(0xE6101724),
                shape = androidx.compose.foundation.shape.RoundedCornerShape(24.dp),
                modifier = Modifier
                    .align(Alignment.BottomEnd)
                    .padding(end = 16.dp, bottom = 24.dp),
            ) {
                TextButton(onClick = vm::cycleDuoRole) {
                    Text(
                        if (duoRole == null) "Modo Dupla" else "Dupla: $duoRole",
                        color = if (duoRole != null) StageAccent else StageDim,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
        }

        // Progresso da rolagem (rodapé).
        val progress = if (scroll.maxValue > 0) {
            (scroll.value.toFloat() / scroll.maxValue).coerceIn(0f, 1f)
        } else 0f
        Box(
            Modifier
                .align(Alignment.BottomStart)
                .fillMaxWidth()
                .height(3.dp)
                .background(Color.White.copy(alpha = 0.10f))
        ) {
            Box(
                Modifier
                    .fillMaxHeight()
                    .fillMaxWidth(progress)
                    .background(StageAccent)
            )
        }

        // Countdown inicial: cobre o texto e só libera leitura/timer quando o
        // microfone está pronto (ou no fallback com aviso).
        if (readingGate) {
            Box(
                Modifier
                    .fillMaxSize()
                    .background(StageBg.copy(alpha = 0.97f))
                    .pointerInput(Unit) { detectTapGestures { } },
                contentAlignment = Alignment.Center,
            ) {
                Column(
                    horizontalAlignment = Alignment.CenterHorizontally,
                    modifier = Modifier.padding(horizontal = 32.dp),
                ) {
                    Text(
                        "Prepare-se",
                        color = StageFg,
                        fontSize = 28.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Spacer(Modifier.height(14.dp))
                    if (prepareCountdown != null) {
                        Text(
                            "$prepareCountdown",
                            color = StageAccent,
                            fontSize = 84.sp,
                            fontWeight = FontWeight.Bold,
                        )
                        Text(
                            "O treino começa em instantes.",
                            color = StageDim,
                            fontSize = 13.sp,
                            textAlign = TextAlign.Center,
                        )
                    } else {
                        CircularProgressIndicator(
                            modifier = Modifier.width(34.dp).height(34.dp),
                            strokeWidth = 3.dp,
                            color = StageAccent,
                        )
                        Spacer(Modifier.height(12.dp))
                        Text(
                            "Abrindo o microfone…",
                            color = StageDim,
                            fontSize = 13.sp,
                            textAlign = TextAlign.Center,
                        )
                    }
                    if (!micWarning.isNullOrBlank()) {
                        Spacer(Modifier.height(14.dp))
                        Text(
                            micWarning.orEmpty(),
                            color = StageAmber,
                            fontSize = 12.sp,
                            textAlign = TextAlign.Center,
                        )
                    }
                    Spacer(Modifier.height(14.dp))
                    Text(
                        "A leitura começa depois da contagem.",
                        color = StageDim.copy(alpha = 0.8f),
                        fontSize = 11.sp,
                        textAlign = TextAlign.Center,
                    )
                }
            }
        }
    }

    val result = analysisState as? AnalysisState.Result
    if (result != null) {
        AnalysisResultSheet(
            result = result,
            speaking = speaking,
            speechReady = speechReady,
            onSpeak = vm::toggleFeedbackSpeech,
            onRestart = {
                vm.restartTraining()
                if (vm.prep.value.mode == TrainMode.ANALYSIS) requestAnalysis()
            },
            onAnotherScope = {
                vm.backToPrep()
            },
            onBack = onBack,
        )
    }
}

@Composable
private fun StageControlBar(
    elapsed: Long,
    totalMinutes: Int,
    running: Boolean,
    timerState: StageTimerState,
    timerEnabled: Boolean,
    onToggleTimer: () -> Unit,
    fontSp: Int,
    onFontDelta: (Int) -> Unit,
    speaking: Boolean,
    speechReady: Boolean,
    onToggleSpeech: () -> Unit,
    readingMode: Boolean,
    analysisAvailable: Boolean,
    analysisActive: Boolean,
    onStartAnalysis: () -> Unit,
    onExit: () -> Unit,
) {
    Surface(
        color = Color(0xE6101724),
        modifier = Modifier
            .fillMaxWidth()
            .windowInsetsPadding(WindowInsets.displayCutout)
    ) {
        Row(
            Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            // Relógio: toque pausa/retoma (tempo de preparação não conta).
            // "Sem cronômetro" esconde o relógio e a meta.
            if (timerEnabled) {
                Column(
                    Modifier
                        .clickable { onToggleTimer() }
                        .padding(horizontal = 6.dp, vertical = 2.dp)
                ) {
                    Text(
                        formatClock(elapsed),
                        color = stageTimerColor(timerState),
                        fontSize = 24.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                    )
                    Text(
                        stageClockSubtitle(elapsed, totalMinutes, running),
                        color = StageDim,
                        fontSize = 11.sp,
                    )
                }
            } else {
                Text(
                    "sem cronômetro",
                    color = StageDim,
                    fontSize = 11.sp,
                    modifier = Modifier.padding(horizontal = 6.dp),
                )
            }
            Spacer(Modifier.weight(1f))
            IconButton(onClick = { onFontDelta(-2) }) {
                Text("A−", color = StageFg, fontWeight = FontWeight.Bold)
            }
            IconButton(onClick = { onFontDelta(2) }) {
                Text("A+", color = StageFg, fontWeight = FontWeight.Bold)
            }
            // T3-A: porta do Ensaio com análise (STT local, sem áudio salvo).
            // "Só leitura" não mostra microfone; sem STT o botão fica inativo.
            if (!readingMode) {
                IconButton(
                    onClick = onStartAnalysis,
                    enabled = !analysisActive && analysisAvailable,
                    modifier = Modifier.semantics {
                        contentDescription = "Treino com análise"
                    },
                ) {
                    Icon(
                        Icons.Default.Mic,
                        contentDescription = null,
                        tint = if (analysisActive || !analysisAvailable) StageDim else StageFg,
                    )
                }
            }
            // T2: ensaio em voz alta (▶ Ouvir / ⏸ Parar) — mesmo rótulo do chat.
            TextButton(onClick = onToggleSpeech, enabled = speechReady) {
                Text(
                    com.bettertalker.app.ui.copilot.speakButtonLabel(speaking),
                    color = if (speechReady) StageFg else StageDim,
                    fontWeight = FontWeight.Bold,
                )
            }
            IconButton(onClick = onExit) {
                Icon(Icons.Default.Close, "Sair do treino", tint = StageFg)
            }
        }
    }
}

/** Subtítulo do relógio: meta/restante (ou tempo excedido). Puro/testável. */
fun stageClockSubtitle(elapsedSec: Long, targetMin: Int, running: Boolean): String {
    val pause = if (running) "" else " · pausado"
    if (targetMin <= 0) return "sem meta$pause"
    val over = stageOvertimeSeconds(elapsedSec, targetMin)
    val base = if (over > 0) {
        "meta ${formatClock(targetMin * 60L)} · excedeu ${formatClock(over)}"
    } else {
        "meta ${formatClock(targetMin * 60L)} · restam ${formatClock(stageRemainingSeconds(elapsedSec, targetMin))}"
    }
    return base + pause
}

/** Barra de controle: iniciar → pausar → retomar → parar. */
@Composable
private fun StageAnalysisBanner(
    state: AnalysisState,
    elapsedSec: Long,
    onPause: () -> Unit,
    onResume: () -> Unit,
    onStop: () -> Unit,
    localStt: Boolean = false,
    modifier: Modifier = Modifier,
) {
    when (state) {
        AnalysisState.Idle, is AnalysisState.Result -> Unit
        AnalysisState.Preparing -> AnalysisSurface(modifier) {
            Row(
                Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                CircularProgressIndicator(
                    modifier = Modifier.width(18.dp).height(18.dp),
                    strokeWidth = 2.dp,
                    color = StageAccent,
                )
                Spacer(Modifier.width(10.dp))
                Column {
                    Text("Preparando microfone…", color = StageFg, fontWeight = FontWeight.Bold)
                    Text(
                        "A leitura começa em instantes.",
                        color = StageDim,
                        fontSize = 11.sp,
                    )
                }
            }
        }
        AnalysisState.Listening -> AnalysisSurface(modifier) {
            Row(
                Modifier.padding(horizontal = 14.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(
                        "● Ouvindo… ${formatClock(elapsedSec)}",
                        color = StageRed,
                        fontWeight = FontWeight.Bold,
                    )
                    Text(
                        if (localStt) {
                            "Áudio não é gravado · transcrição 100% local (Sherpa)."
                        } else {
                            "Áudio não é gravado · o serviço do sistema pode usar a rede."
                        },
                        color = StageDim,
                        fontSize = 11.sp,
                    )
                }
                TextButton(onClick = onPause) { Text("Pausar", color = StageFg) }
                TextButton(onClick = onStop) {
                    Text("Parar", color = StageFg, fontWeight = FontWeight.Bold)
                }
            }
        }
        AnalysisState.Paused -> AnalysisSurface(modifier) {
            Row(
                Modifier.padding(horizontal = 14.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(
                        "⏸ Pausado — ${formatClock(elapsedSec)}",
                        color = StageAmber,
                        fontWeight = FontWeight.Bold,
                    )
                    Text("Transcrição preservada.", color = StageDim, fontSize = 11.sp)
                }
                TextButton(onClick = onResume) { Text("Retomar", color = StageFg) }
                TextButton(onClick = onStop) {
                    Text("Parar", color = StageFg, fontWeight = FontWeight.Bold)
                }
            }
        }
        AnalysisState.Processing -> AnalysisSurface(modifier) {
            Row(
                Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                CircularProgressIndicator(
                    modifier = Modifier.width(18.dp).height(18.dp),
                    strokeWidth = 2.dp,
                    color = StageAccent,
                )
                Spacer(Modifier.width(10.dp))
                Text("Analisando…", color = StageFg, fontWeight = FontWeight.Bold)
            }
        }
        is AnalysisState.Interrupted -> AnalysisSurface(modifier) {
            Column(Modifier.padding(horizontal = 14.dp, vertical = 8.dp)) {
                Text(
                    "⚠ Serviço de voz interrompeu",
                    color = StageAmber,
                    fontWeight = FontWeight.Bold,
                )
                Text(state.message, color = StageFg, fontSize = 12.sp)
                Text("Transcrição preservada.", color = StageDim, fontSize = 11.sp)
                Row {
                    TextButton(onClick = onResume) { Text("Retomar") }
                    TextButton(onClick = onStop) { Text("Parar") }
                }
            }
        }
    }
}

@Composable
private fun AnalysisSurface(
    modifier: Modifier,
    content: @Composable () -> Unit,
) {
    Surface(
        color = Color(0xE6101724),
        shape = androidx.compose.foundation.shape.RoundedCornerShape(14.dp),
        modifier = modifier.fillMaxWidth(),
    ) { content() }
}

/** CTA quando a permissão do microfone é negada; o timer não para. */
@Composable
private fun MicDeniedBanner(
    onRetry: () -> Unit,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        color = Color(0xE6101724),
        shape = androidx.compose.foundation.shape.RoundedCornerShape(14.dp),
        modifier = modifier,
    ) {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 8.dp)) {
            Text(
                "Microfone não permitido. O timer continua.",
                color = StageFg,
                fontWeight = FontWeight.Medium,
            )
            Row {
                TextButton(onClick = onRetry) { Text("Permitir") }
                TextButton(onClick = onDismiss) { Text("Agora não") }
            }
        }
    }
}

/** Sheet com métricas + 4 blocos de feedback local. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun AnalysisResultSheet(
    result: AnalysisState.Result,
    speaking: Boolean,
    speechReady: Boolean,
    onSpeak: () -> Unit,
    onRestart: () -> Unit,
    onAnotherScope: () -> Unit,
    onBack: () -> Unit,
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val metrics = result.metrics
    val feedback = result.feedback
    var showTechnicalDetails by remember { mutableStateOf(false) }
    ModalBottomSheet(onDismissRequest = onBack, sheetState = sheetState) {
        Column(
            Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp)
                .padding(bottom = 24.dp),
        ) {
            Text(
                "Resultado do treino",
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.SemiBold,
            )
            Text(
                "Veja como foi seu ensaio e o que praticar na próxima vez.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 4.dp),
            )
            buildFriendlyMetricLines(metrics, result.targetMinutes).forEachIndexed { index, line ->
                Text(
                    line,
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (!metrics.hasEnoughSpeech && index > 0) {
                        MaterialTheme.colorScheme.tertiary
                    } else {
                        MaterialTheme.colorScheme.onSurface
                    },
                    modifier = Modifier.padding(top = if (index == 0) 8.dp else 2.dp),
                )
            }
            TextButton(
                onClick = { showTechnicalDetails = !showTechnicalDetails },
                modifier = Modifier.padding(top = 2.dp),
            ) {
                Text(
                    if (showTechnicalDetails) "Ocultar detalhes técnicos"
                    else "Ver detalhes técnicos",
                    style = MaterialTheme.typography.labelMedium,
                )
            }
            if (showTechnicalDetails) {
                val details = buildList {
                    add("Palavras captadas: ${metrics.spokenWords}")
                    val speechSecLabel = if (metrics.speechDurationSec > 0) {
                        "${metrics.speechDurationSec}s"
                    } else {
                        "não disponível"
                    }
                    add("Duração da fala: $speechSecLabel · Sessão: ${metrics.sessionDurationSec}s")
                    if (metrics.hasEnoughSpeech) {
                        add("Ritmo medido: ${metrics.wpm} wpm (referência: ${metrics.targetWpm} wpm)")
                        add("Cobertura medida do texto alvo: ${metrics.coveragePercent}%")
                    } else {
                        add("Ritmo e cobertura: amostra insuficiente para avaliação confiável.")
                    }
                    add(
                        "Palavras de enchimento detectadas na transcrição: ${metrics.fillerTotal}" +
                            if (metrics.fillerCounts.isNotEmpty()) {
                                " (" + metrics.fillerCounts.entries.joinToString(", ") {
                                    "${it.key}: ${it.value}"
                                } + ")"
                            } else ""
                    )
                    if (metrics.hasEnoughSpeech && metrics.missingTerms.isNotEmpty()) {
                        add("Termos não detectados na transcrição: ${metrics.missingTerms.joinToString(", ")}")
                    }
                    if (result.targetMinutes > 0) {
                        add("Meta de duração: ${result.targetMinutes} min")
                    } else {
                        add("Meta de duração: não informada")
                    }
                }
                details.forEach { detail ->
                    Text(
                        detail,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(top = 2.dp),
                    )
                }
            }
            result.warning?.takeIf { it.isNotBlank() }?.let {
                Text(
                    "Aviso: $it",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.tertiary,
                    modifier = Modifier.padding(top = 6.dp),
                )
            }
            HorizontalDivider(Modifier.padding(vertical = 12.dp))
            FeedbackBlock("O que você fez bem", feedback.good)
            FeedbackBlock(
                "O que pode melhorar",
                feedback.improveWhat.ifEmpty {
                    listOf("Nada importante para mudar agora. Continue praticando do mesmo jeito.")
                },
            )
            FeedbackBlock("Como melhorar", feedback.howToImprove)
            FeedbackBlock("O que praticar no próximo ensaio", listOf(feedback.nextPractice))
            Spacer(Modifier.height(12.dp))
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                TextButton(
                    onClick = onRestart,
                    modifier = Modifier.heightIn(min = 48.dp),
                ) { Text("Treinar de novo") }
                TextButton(
                    onClick = onAnotherScope,
                    modifier = Modifier.heightIn(min = 48.dp),
                ) { Text("Treinar outro trecho") }
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                TextButton(
                    onClick = onSpeak,
                    enabled = speechReady,
                    modifier = Modifier.heightIn(min = 48.dp),
                ) {
                    Text(
                        if (speaking) "⏸ Parar" else "▶ Ouvir feedback",
                        color = if (speechReady) MaterialTheme.colorScheme.primary
                        else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Spacer(Modifier.weight(1f))
                TextButton(
                    onClick = onBack,
                    modifier = Modifier.heightIn(min = 48.dp),
                ) { Text("Voltar") }
            }
            Text(
                if (result.usedLocalEngine) {
                    "Áudio não foi gravado. A transcrição foi descartada. " +
                        "O reconhecimento foi feito localmente neste aparelho."
                } else {
                    "Áudio não foi gravado. A transcrição foi descartada. " +
                        "O reconhecimento usa o serviço do sistema e pode usar a rede."
                },
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun FeedbackBlock(title: String, lines: List<String>) {
    Text(
        title,
        style = MaterialTheme.typography.titleSmall,
        fontWeight = FontWeight.SemiBold,
        color = MaterialTheme.colorScheme.primary,
        modifier = Modifier.padding(top = 8.dp),
    )
    lines.forEach { line ->
        Text(
            "• $line",
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.padding(top = 2.dp),
        )
    }
}
