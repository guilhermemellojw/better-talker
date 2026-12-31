package com.bettertalker.app.ui.copilot

import com.bettertalker.app.ui.theme.CONTENT_BLOCK_ALPHA

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.ContentTransform
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.interaction.DragInteraction
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.VolumeUp
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.OpenInNew
import androidx.compose.material.icons.filled.Psychology
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import com.bettertalker.app.data.util.PasteKind
import com.bettertalker.app.data.util.decodeHtmlEntities
import com.bettertalker.app.data.util.pasteApplyFeedback
import com.bettertalker.app.data.util.stripInternalTags
import com.bettertalker.app.data.util.stripIncompleteInternalTagSuffix
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.UriHandler
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.toggleableState
import androidx.compose.ui.state.ToggleableState
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.bettertalker.app.data.bible.BibleReferenceOccurrence
import com.bettertalker.app.data.bible.BibleReferenceSpanDetector
import com.bettertalker.app.data.publication.PublicationReferenceSpanDetector
import com.bettertalker.app.data.copilot.ChatRunState
import com.bettertalker.app.data.copilot.DiagnosisNextStep
import com.bettertalker.app.data.copilot.PointCoachingNextStep
import com.bettertalker.app.data.copilot.PointReviewNextStep
import com.bettertalker.app.data.copilot.PracticeSnapshot
import com.bettertalker.app.data.copilot.ResolvedChatNav
import com.bettertalker.app.data.copilot.CardCapturedFrom
import com.bettertalker.app.data.copilot.CardPayload
import com.bettertalker.app.data.copilot.CardStatus
import com.bettertalker.app.data.copilot.CardSuggestedAction
import com.bettertalker.app.data.copilot.canInsertCard
import com.bettertalker.app.data.copilot.canReplaceCard
import com.bettertalker.app.data.copilot.cardStatusLabel
import com.bettertalker.app.data.copilot.extractCardText
import com.bettertalker.app.data.copilot.FocusSources
import com.bettertalker.app.data.copilot.TurnPhase
import com.bettertalker.app.data.copilot.TurnUiState
import com.bettertalker.app.data.copilot.focusStatusLabel
import com.bettertalker.app.data.copilot.refDisplayLabel
import com.bettertalker.app.data.copilot.refGroupHeader
import com.bettertalker.app.data.copilot.refGroupKey
import com.bettertalker.app.data.copilot.refUnitLabel
import com.bettertalker.app.data.llm.LocalPhase
import com.bettertalker.app.data.util.BASE_PUBS
import com.bettertalker.app.data.util.OutlineSection
import com.bettertalker.app.data.util.RefDetector
import com.bettertalker.app.data.util.SourceAction
import com.bettertalker.app.data.util.actionLabel
import com.bettertalker.app.data.util.citationReason
import com.bettertalker.app.data.voice.PttState
import com.bettertalker.app.data.voice.PttSttChoice
import com.bettertalker.app.data.voice.VoiceInputState
import com.bettertalker.app.ui.components.MdBlock
import com.bettertalker.app.ui.components.PasteDestination
import com.bettertalker.app.ui.components.BIBLE_LINK_URI_PREFIX
import com.bettertalker.app.ui.components.PublicationDisplayLink
import com.bettertalker.app.ui.components.PUBLICATION_LINK_URI_PREFIX
import com.bettertalker.app.ui.components.ReferenceTarget
import com.bettertalker.app.ui.components.bibleDisplayLinks
import com.bettertalker.app.ui.components.publicationDisplayLinks
import com.bettertalker.app.ui.components.referenceIdFromUri
import com.bettertalker.app.ui.components.referenceTargetFromUri
import com.bettertalker.app.ui.components.toReferenceTarget
import com.bettertalker.app.ui.components.PastePreviewSheet
import com.bettertalker.app.ui.components.PasteSheetRequest
import com.bettertalker.app.ui.components.inline
import com.bettertalker.app.ui.components.InlineBibleLink
import com.bettertalker.app.ui.components.parseBlocks
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Conversa com o Copilot (exclusiva do FAB do editor). Histórico salvo por nota.
 * Todo o guia (seções, draft, refs, bases) vive aqui como mensagem/comando.
 */
/** M2a: fade de entrada/saída das mensagens (dentro da faixa 150–250 ms). */
private const val STREAM_CROSSFADE_MS = 180

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ChatScreen(
    vm: CopilotViewModel,
    onBack: () -> Unit,
    onInsert: (text: String, heading: String?) -> Unit,
    onOpenLibrary: () -> Unit,
    /** Aba Assistente: sem seta de voltar e com ação "Abrir nota". */
    embedded: Boolean = false,
    onOpenNote: (() -> Unit)? = null,
    /** Ação de "abrir editor" dos cards de fontes; default = voltar. */
    onOpenEditor: (() -> Unit)? = null,
    /** Fatia 4: navegação de seção/Treino/Palco vinda do chat ou da sugestão. */
    onNavigate: (ResolvedChatNav) -> Unit = {},
    /** Fatia 5: snapshot de prática da nota ativa (só no Assistente). */
    practiceContext: PracticeSnapshot? = null,
    /** v4.0 Walkie: seta de volta ao modo walkie no chat embutido. */
    onBackToWalkie: (() -> Unit)? = null,
    /** v4.0 Walkie: “Digitar” abre o chat com o campo focado. */
    focusComposerOnStart: Boolean = false,
    onComposerFocusConsumed: () -> Unit = {},
    /** UX-REF-1A2: abre uma referência bíblica no leitor local. */
    onOpenBibleReference: ((BibleReferenceOccurrence) -> Unit)? = null,
    /** UX-REF-1B.3-B1: abre uma referência de publicação. */
    onOpenPublicationReference: ((PublicationDisplayLink) -> Unit)? = null,
    /** UX-REF-1D: alvo exato com âncora para o host abrir o leitor local. */
    onOpenReference: ((ReferenceTarget) -> Unit)? = null,
    /** v4.0: PTT; null mantém o microfone legado (sem uso nas rotas atuais). */
    pttState: PttState? = null,
    pttPartial: String = "",
    pttChoice: PttSttChoice? = null,
    pttError: String? = null,
    onPttPress: () -> Unit = {},
    onPttRelease: () -> Unit = {},
    onPttCancel: () -> Unit = {},
    onPttErrorShown: () -> Unit = {},
    headings: List<String> = emptyList(),
    // T2 (Mini Discurso P2): o mesmo DraftSheet do editor, hospedado no chat
    // para o fluxo "conversar → gerar" sem trocar de tela.
    draftState: com.bettertalker.app.ui.editor.DraftUiState =
        com.bettertalker.app.ui.editor.DraftUiState.Idle,
    draftSections: List<com.bettertalker.app.ui.editor.SectionUiState> = emptyList(),
    onDraftAccept: () -> Unit = {},
    onDraftDismiss: () -> Unit = {},
    onDraftUndo: () -> Unit = {},
    onDraftRetry: () -> Unit = {},
    onDraftNext: () -> Unit = {},
    onDraftContinue: () -> Unit = {},
) {
    val messages by vm.messages.collectAsState()
    val canTransformSelection by vm.canTransformSelection.collectAsState()
    val busy by vm.chatBusy.collectAsState()
    val runState by vm.runState.collectAsState()
    // Fases de progresso do provider (o DeepSeek alimenta Generating/parcial).
    val localPhase by vm.localPhase.collectAsState()
    val localPartial by vm.localPartial.collectAsState()
    val localRetry by vm.localRetry.collectAsState()
    val localReasoning by vm.localReasoning.collectAsState()
    val activeTurn by vm.activeTurn.collectAsState()
    val simpleMode by vm.simpleMode.collectAsState()
    val scopeLoading by vm.scopeLoading.collectAsState()
    val thinkingMode by vm.thinkingMode.collectAsState()
    // #17-fix: parcial limpo durante o streaming (só marcadores internos —
    // HTML/markdown intactos; marcador sem par = removido como órfão).
    val cleanedPartial = remember(localPartial) { stripInternalTags(localPartial) }
    // #reasoning-ui: estado do bloco "Pensando…" (transitório, por turno).
    // Fica no escopo da tela para o auto-scroll enxergar o auto-colapso.
    var reasoningExpanded by remember { mutableStateOf(false) }
    var reasoningDone by remember { mutableStateOf(false) }
    var reasoningVisible by remember { mutableStateOf(true) }
    LaunchedEffect(localReasoning.isNotBlank(), cleanedPartial.isNotBlank()) {
        if (localReasoning.isNotBlank()) {
            reasoningVisible = true
            reasoningDone = false
            reasoningExpanded = false
        }
        if (localReasoning.isNotBlank() && cleanedPartial.isNotBlank()) {
            // Conteúdo começou: colapsa e mantém só o cabeçalho por 2s.
            reasoningDone = true
            reasoningExpanded = false
            delay(2_000)
            if (!reasoningExpanded) reasoningVisible = false
        }
    }
    // Onboarding F2a: prontidão da nota (banner de setup) + refresh na entrada.
    val readiness by vm.readiness.collectAsState()
    // T2 (chat minimalista): visibilidade combinada no VM (só 1ª vez).
    val showSetupBanner by vm.showSetupBanner.collectAsState()
    LaunchedEffect(vm) { vm.refreshReadiness() }
    val evidence by vm.chatEvidence.collectAsState()
    val evidenceSummary by vm.evidenceSummary.collectAsState()
    val focusSources by vm.focusSources.collectAsState()
    val sourcesNeeded by vm.sourcesNeeded.collectAsState()
    val contextText by vm.contextLabelText.collectAsState()
    // T4: nome do tópico em foco (confirmação da inserção).
    val topicName by vm.topicName.collectAsState()
    // T5: destinos do seletor — tópicos (BODY) da nota; sem seções, headings legados.
    val topicDests by vm.insertDestinations.collectAsState()
    val destinations = remember(topicDests, headings) {
        insertionDestinations(topicDests, headings)
    }
    // F2.3: escopo da conversa (tópico vs. global).
    val chatScope by vm.chatScope.collectAsState()
    // Modo guiado seção-a-seção: seções reais do editor (navegação + indicador).
    val guideSections by vm.guideSections.collectAsState()
    // 3.4: foco do próximo turno (Tópico ↔ Discurso inteiro).
    val focusMode by vm.focusMode.collectAsState()
    val guideIndex = remember(guideSections, chatScope) {
        guideSections.indexOfFirst { it.id == chatScope }
    }
    val guideCurrent = if (guideIndex >= 0) guideSections[guideIndex] else null
    val noteTitle by vm.noteTitle.collectAsState()
    var focusMenuOpen by remember { mutableStateOf(false) }
    val proposal by vm.proposal.collectAsState()
    // FALTA-2: proposta de ESTRUTURA da seção (coexiste com a de texto).
    val structureProposal by vm.structureProposal.collectAsState()
    // 1C.2.1B2C: pergunta de substituição de decisão após um aceite B1.
    val decisionSupersessionPrompt by vm.decisionSupersessionPrompt.collectAsState()
    // 1C.2.2A: visão somente leitura da memória persistida.
    val decisionMemoryUi by vm.decisionMemoryUi.collectAsState()
    val decisionMemoryNotice by vm.decisionMemoryNotice.collectAsState()
    // F5b (Modo C): proposta de estrutura da NOTA inteira (texto colado).
    val noteStructureProposal by vm.noteStructureProposal.collectAsState()
    // #15d-escopo: sugestão de vincular publicações (RAG fraco por escopo).
    val scopeSuggestion by vm.scopeSuggestion.collectAsState()
    // Fatia 4: próximo passo de mentoria (só executa com o toque).
    val nextStep by vm.nextStepSuggestion.collectAsState()
    // F5d (Modo B): opções de ângulos para um tema do zero.
    val multiProposal by vm.multiProposal.collectAsState()
    val insert by vm.insertReq.collectAsState()
    val sectionBusy by vm.sectionBusy.collectAsState()
    val outlineInfo by vm.outlineInfo.collectAsState()
    val outlineSections by vm.outlineSections.collectAsState()
    val merges by vm.merges.collectAsState()
    val draft by vm.draft.collectAsState()
    val snack = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()
    // Card-first: “Texto inserido” + “Desfazer” sem criar mensagem no chat.
    LaunchedEffect(vm) {
        vm.cardEvents.collect { event ->
            val result = snack.showSnackbar(
                message = event.message,
                actionLabel = event.undoMessageId?.let { "Desfazer" },
                duration = SnackbarDuration.Short,
            )
            if (result == SnackbarResult.ActionPerformed) {
                event.undoMessageId?.let { vm.undoCard(it) }
            }
        }
    }
    val ctx = LocalContext.current
    // v4.0: erro de PTT/permissão vira snackbar, nunca mensagem no fio.
    LaunchedEffect(pttError) {
        val message = pttError ?: return@LaunchedEffect
        snack.showSnackbar(message)
        onPttErrorShown()
    }
    // M2a: motion respeita a escala de animação do sistema (0 = instantâneo).
    val motionScale = rememberMotionScale()
    val cardMotion = motionMillis(CARD_MOTION_MS, motionScale)
    val streamFade = motionMillis(STREAM_CROSSFADE_MS, motionScale)
    // Fatia v4.0/fix-scroll: a sessão da nota é a chave do estado da lista.
    // Sem isso, trocar de nota no Assistente reaproveita posição/“seen” da
    // conversa anterior. `rememberSaveable` preserva a posição ao trocar de aba.
    val listState = rememberSaveable(vm, saver = LazyListState.Saver) { LazyListState() }
    val dl = rememberDownloadCtl(vm, snack)
    var input by rememberSaveable { mutableStateOf("") }
    // #26-fix-c: pergunta em edição — o próximo envio SUBSTITUI a antiga
    // (soft delete) em vez de duplicá-la. Zerado ao trocar de escopo.
    var editingMessageId by rememberSaveable { mutableStateOf<String?>(null) }
    var editingMessageAt by rememberSaveable { mutableStateOf(0L) }
    LaunchedEffect(chatScope) {
        editingMessageId = null
        editingMessageAt = 0L
    }
    var showAttach by remember { mutableStateOf(false) }
    var showPublications by remember { mutableStateOf(false) }
    // Fase B: porta única de colar material (prévia antes de aplicar).
    var showPasteSheet by remember { mutableStateOf(false) }
    var confirmClear by remember { mutableStateOf(false) }
    var showDecisionMemory by rememberSaveable { mutableStateOf(false) }
    // v2.7.2 (Sessão 2): "Limpar conversa" no topo, independente do tipo da
    // última mensagem. Antes, o item vivia só no ⋯ das respostas de texto;
    // cards/propostas (kinds sem MessageActions) deixavam a conversa sem clear.
    var topMenuOpen by remember { mutableStateOf(false) }
    var showAdvancedOptions by remember { mutableStateOf(false) }
    var showAllShortcuts by remember { mutableStateOf(false) }
    LaunchedEffect(topMenuOpen) {
        if (!topMenuOpen) showAdvancedOptions = false
    }
    LaunchedEffect(simpleMode) {
        if (!simpleMode) showAllShortcuts = false
    }
    // T3 (voz): STT nativo — estado, permissão, cronômetro e foco do composer.
    val voiceState by vm.voiceState.collectAsState()
    val voiceNotice by vm.voiceNotice.collectAsState()
    var voiceSeconds by remember { mutableIntStateOf(0) }
    val composerFocus = remember { FocusRequester() }
    val micPermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (!granted) {
            scope.launch { snack.showSnackbar("Permita o microfone para usar o PTT.") }
        }
    }
    LaunchedEffect(voiceState) {
        if (voiceState is VoiceInputState.Listening) {
            voiceSeconds = 0
            while (true) {
                delay(1000)
                voiceSeconds += 1
            }
        } else {
            voiceSeconds = 0
        }
    }
    LaunchedEffect(voiceNotice) {
        val notice = voiceNotice ?: return@LaunchedEffect
        snack.showSnackbar(notice)
        vm.consumeVoiceNotice()
    }
    LaunchedEffect(voiceState) {
        when (val v = voiceState) {
            is VoiceInputState.Result -> {
                // Transcrição cai no composer, editável, com foco.
                input = v.text
                composerFocus.requestFocus()
                vm.consumeVoiceResult()
            }
            is VoiceInputState.Error -> {
                snack.showSnackbar(v.message)
                vm.consumeVoiceResult()
            }
            else -> Unit
        }
    }
    LaunchedEffect(Unit) {
        if (focusComposerOnStart) {
            delay(180)
            composerFocus.requestFocus()
            onComposerFocusConsumed()
        }
    }
    DisposableEffect(Unit) {
        onDispose {
            vm.cancelVoiceInput()
            vm.stopSpeaking()
            onPttCancel()
        }
    }
    // T4 (voz): leitura em voz alta das respostas (TTS nativo).
    val ttsReady by vm.ttsReady.collectAsState()
    val ttsInitialized by vm.ttsInitialized.collectAsState()
    val ttsSpeaking by vm.ttsSpeaking.collectAsState()
    // v4.0: PTT — permissão no primeiro toque, barge-in e liberação em background.
    val pttPressChecked: () -> Unit = {
        if (ctx.checkSelfPermission(Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            micPermission.launch(Manifest.permission.RECORD_AUDIO)
        } else {
            if (ttsSpeaking) vm.stopSpeaking()
            if (busy) vm.stopGeneration()
            onPttPress()
        }
    }
    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_STOP) {
                // Background/tela bloqueada: microfone e TTS nunca ficam vivos.
                onPttCancel()
                vm.stopSpeaking()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }
    val voiceActive = voiceState is VoiceInputState.Listening ||
        voiceState is VoiceInputState.Processing
    var speakingId by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(ttsSpeaking) {
        if (!ttsSpeaking) speakingId = null
    }
    LaunchedEffect(ttsInitialized, ttsReady) {
        if (ttsInitialized && !ttsReady) {
            snack.showSnackbar(com.bettertalker.app.data.voice.TTS_LANGUAGE_UNAVAILABLE)
        }
    }
    // auto-scroll só se já estiver no fim; senão acumula pílula "novas"
    var unseenCount by rememberSaveable(vm) { mutableStateOf(0) }
    // Mantém o último número durante o exit da pílula (não mostra "0 novas").
    var pillCount by rememberSaveable(vm) { mutableStateOf(0) }
    LaunchedEffect(unseenCount) { if (unseenCount > 0) pillCount = unseenCount }
    val pillMotion = motionMillis(PILL_MOTION_MS, motionScale)
    val bottomTolerancePx = with(LocalDensity.current) {
        AT_BOTTOM_TOLERANCE_DP.dp.roundToPx()
    }
    val atBottom by remember(listState, bottomTolerancePx) {
        derivedStateOf {
            val layout = listState.layoutInfo
            val last = layout.visibleItemsInfo.lastOrNull()
            isAtListBottom(
                totalItems = layout.totalItemsCount,
                lastVisibleIndex = last?.index,
                lastVisibleEnd = (last?.offset ?: 0) + (last?.size ?: 0),
                viewportEnd = layout.viewportEndOffset,
                tolerancePx = bottomTolerancePx,
            )
        }
    }
    // M1: o item do turno é único e usa `turn-<turnId>`; o final persistido
    // assume a mesma key quando chega, sem duplicar typing/streaming/final.
    val finalTurnInMessages = activeTurn?.finalMessageId?.let { id ->
        messages.any { it.id == id }
    } ?: false
    val showActiveTurn = activeTurn?.let { turn ->
        when (turn.phase) {
            TurnPhase.WAITING, TurnPhase.REASONING, TurnPhase.STREAMING -> true
            TurnPhase.DONE -> turn.finalMessageId != null && !finalTurnInMessages
            TurnPhase.CANCELLED -> turn.finalMessageId == null || !finalTurnInMessages
            TurnPhase.ERROR -> true
        }
    } ?: false
    // UX-2.3: o handoff do turno (streaming → mensagem persistida no Room)
    // é identificado pela identidade real do turno, não pela contagem de
    // mensagens. A resposta final já era o item `turn-<turnId>`; quando ela
    // chega ao Room, não é uma mensagem nova (nem novidade, nem scroll extra).
    var handoffConsumed by remember(activeTurn?.turnId) { mutableStateOf(false) }
    val turnHandoffPresence = isTurnHandoff(activeTurn, messages)
    val handoffArrival = isTurnHandoffArrival(turnHandoffPresence, handoffConsumed)
    val hiddenTurnMessage = hasHiddenTurnMessage(showActiveTurn, activeTurn, messages)
    val renderedMessages = renderedMessageCount(messages.size, hiddenTurnMessage)
    // T2 (Bug #13): índice do último item do LazyColumn — alvo do auto-scroll
    // "para o fim" (garante os botões da última resposta visíveis).
    val runStateItems = if (activeTurn != null) {
        if (showActiveTurn) 1 else 0
    } else {
        runStateItemCount(runState)
    }
    // M2a: erro avulso só quando NÃO há turno ativo (nunca os dois).
    val showStandaloneError = shouldShowStandaloneError(activeTurn, runState)
    // #25-fix-a/#26-fix: há card de proposta/estrutura no fim da lista?
    // (alvo do "fim" E gatilho da pílula quando o turno gera só proposta)
    val hasProposal = proposal != null || structureProposal != null ||
        noteStructureProposal != null || multiProposal != null || scopeSuggestion
    val lastItemIndex = chatLastItemIndex(
        messageCount = renderedMessages,
        hasContext = messages.isNotEmpty(),
        hasTopicEmpty = messages.isEmpty() && chatScope != null,
        hasProvenance = evidence.isNotEmpty(),
        hasProposal = hasProposal,
        runStateItems = runStateItems
    )
    // M2a: âncora do turno (não o último card/proposta).
    // UX-2.2: proveniência e propostas podem coexistir e ficam entre as
    // mensagens e o turno. Conta cada item renderizado, na mesma ordem da
    // LazyColumn, em vez de usar um booleano.
    val itemsBeforeActiveTurn =
        provenanceItemCount(evidence.size, focusSources != null) +
            proposalItemCount(
                proposal != null,
                structureProposal != null,
                multiProposal != null,
                noteStructureProposal != null,
                scopeSuggestion,
            )
    val turnAnchor = turnAnchorIndex(
        messageCount = renderedMessages,
        hasContext = messages.isNotEmpty(),
        // UX-2.2 edge: a LazyColumn renderiza "thread-empty" sempre que
        // messages.isEmpty(), inclusive em Discurso inteiro (chatScope null).
        // lastMessageIndex/chatLastItemIndex permanecem com sua regra própria.
        hasThreadEmpty = messages.isEmpty(),
        activeTurnVisible = showActiveTurn,
        itemsBeforeTurn = itemsBeforeActiveTurn,
    )

    val outlinePicker = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.OpenDocument()
    ) { uri -> if (uri != null) vm.importOutlineFile(uri) }

    LaunchedEffect(insert) {
        val req = insert
        if (req != null) {
            onInsert(req.text, req.heading)
            vm.consumeInsert()
            // T4: confirmação com o tópico em foco (sem foco: "na nota").
            scope.launch { snack.showSnackbar(insertConfirmation(topicName)) }
        }
    }
    // T3 (P2 estético): "seguir o fim" — o chat acompanha mensagens novas e o
    // parcial do streaming; o usuário "solta" ao arrastar para cima e reata
    // pelo botão "novas". Antes, a checagem de layout corria com a própria
    // inserção do item e o fim do texto ficava abaixo do fold.
    // #fix-scroll: preserva a posição e o "seguir o fim" ao trocar de aba.
    var followEnd by rememberSaveable(vm) { mutableStateOf(true) }
    // #fix-scroll: o primeiro carregamento NÃO anima pelo histórico — ele
    // posiciona instantaneamente no fim e libera os auto-scrolls seguintes.
    var initialScrollDone by rememberSaveable(vm) { mutableStateOf(false) }
    // M2a: distingue o primeiro frame do turno (âncora no início) dos updates
    // de streaming (âncora no fim do texto).
    var seenTurnId by rememberSaveable(vm) { mutableStateOf<String?>(null) }
    // #25-fix-a/#26-fix: o que já foi "visto" — distingue CHEGADA de remoção
    // (fechar proposta não conta como novidade). Saveable: voltar da aba não
    // pode reinterpretar o histórico inteiro como mensagem nova.
    var seenMessages by rememberSaveable(vm) { mutableStateOf(0) }
    var seenProposal by rememberSaveable(vm) { mutableStateOf(false) }
    LaunchedEffect(listState) {
        listState.interactionSource.interactions.collect { i ->
            when (i) {
                // O dedo encostou: para de puxar o fim IMEDIATAMENTE. Antes
                // só parava no Stop, então o parcial brigava com o arrasto.
                is DragInteraction.Start -> followEnd = false
                is DragInteraction.Stop, is DragInteraction.Cancel ->
                    followEnd = !listState.canScrollForward
                else -> Unit
            }
        }
    }
    LaunchedEffect(messages.size, hasProposal, showActiveTurn) {
        if (handoffArrival) {
            handoffConsumed = true
        }
        // #25-fix-a/#26-fix: o efeito observa mensagem E proposta, mas conta
        // UMA vez por evento (mensagem+proposta juntas = 1); a proposta entra
        // na TRANSIÇÃO falsa→verdadeira (removê-la/fechar não conta). Alvo:
        // mensagem nova → última MENSAGEM; proposta no fim → último ITEM
        // (o card renderiza depois das mensagens).
        //
        // #fix-scroll: o primeiro carregamento não vazio é posicionado de
        // forma INSTANTÂNEA no fim. Só depois de `initialScrollDone` os
        // efeitos de mensagem/turno/parcial podem animar.
        val firstLoad = !initialScrollDone && (messages.isNotEmpty() || hasProposal)
        // UX-2.3: o handoff do turno não conta como mensagem nova.
        val messageAdded = messages.size > seenMessages && !handoffArrival
        val proposalAdded = hasProposal && !seenProposal
        seenMessages = messages.size
        seenProposal = hasProposal
        if (handoffArrival && !proposalAdded) {
            // Handoff isolado: não é novidade. Room antes de DONE acompanha
            // turnAnchor (turno visível); DONE antes de Room preserva a posição
            // via turnAnchor, que cai na mensagem persistida quando o turno
            // deixa de ser visível. Nunca volta à última mensagem anterior.
            if (followEnd && atBottom) {
                if (firstLoad) {
                    listState.scrollToItem(turnAnchor, Int.MAX_VALUE)
                    initialScrollDone = true
                } else {
                    listState.animateScrollToItem(turnAnchor, Int.MAX_VALUE)
                }
            }
            return@LaunchedEffect
        }
        when (val action = messagesEffect(
            messageAdded = messageAdded,
            proposalAdded = proposalAdded,
            messageCount = messages.size,
            hasContext = messages.isNotEmpty(),
            hasTopicEmpty = messages.isEmpty() && chatScope != null,
            lastItemIndex = lastItemIndex,
            followEnd = followEnd,
            initialLoad = firstLoad,
            atBottom = atBottom,
        )) {
            is MessagesEffect.ScrollTo -> {
                if (action.instant) {
                    listState.scrollToItem(action.index, Int.MAX_VALUE)
                    initialScrollDone = true
                } else {
                    listState.animateScrollToItem(action.index)
                }
            }
            MessagesEffect.CountUnseen -> unseenCount++
            MessagesEffect.Nothing -> Unit
        }
    }
    // #25-fix-a: voltar a seguir o fim (pílula ou arrasto até o fim) zera o contador.
    LaunchedEffect(followEnd) { if (followEnd) unseenCount = 0 }
    // T3: o parcial do streaming cresce DENTRO do mesmo item — rola junto.
    // #reasoning-ui: enquanto o cabeçalho "Pensando…" está na janela de 2s
    // após o content começar, ancora no TOPO do item para o usuário ver o
    // auto-colapso; depois volta a seguir o FIM do texto.
    LaunchedEffect(localPartial, reasoningVisible, localReasoning, initialScrollDone) {
        if (!initialScrollDone) return@LaunchedEffect
        if (activeTurn == null && localPartial.isNotBlank() && followEnd) {
            val keepHeader = reasoningVisible && localReasoning.isNotBlank()
            if (keepHeader) {
                // Âncora de topo é imediata (o cabeçalho precisa ficar visível).
                listState.scrollToItem(lastItemIndex, 0)
            } else {
                // Transição do reasoning para o fim: anima em vez de saltar.
                listState.animateScrollToItem(lastItemIndex, Int.MAX_VALUE)
            }
        }
    }
    // #reasoning-ui: o bloco "Pensando…" pode ser o primeiro conteúdo do item
    // (antes do partial). Sem este scroll ele nasce abaixo da viewport e o
    // usuário nunca vê o cabeçalho. Alinha o fim do item, como o parcial.
    LaunchedEffect(localReasoning, initialScrollDone) {
        if (!initialScrollDone) return@LaunchedEffect
        if (activeTurn == null && localReasoning.isNotBlank() && localPartial.isBlank() && followEnd) {
            listState.animateScrollToItem(lastItemIndex, Int.MAX_VALUE)
        }
    }
    // M2a: âncora estável no TURNO (turnId), não no slot de streaming/final.
    // Primeiro frame do turno → topo; updates → fim do texto (se followEnd).
    LaunchedEffect(
        activeTurn?.turnId,
        activeTurn?.partialText?.length,
        activeTurn?.phase,
        initialScrollDone,
    ) {
        if (!initialScrollDone) return@LaunchedEffect
        val turn = activeTurn
        if (followEnd && showActiveTurn && turn != null) {
            if (seenTurnId != turn.turnId) {
                seenTurnId = turn.turnId
                listState.scrollToItem(turnAnchor, 0)
            } else {
                listState.animateScrollToItem(turnAnchor, Int.MAX_VALUE)
            }
        }
    }
    // #ui-polish (Item 4): teclado — se o usuário já acompanhava o fim, a
    // lista continua colada no fundo quando o IME encolhe o viewport.
    // (O padding do IME fica SÓ no composer; a lista não o duplica.)
    val imeBottom = WindowInsets.ime.getBottom(LocalDensity.current)
    LaunchedEffect(imeBottom, initialScrollDone) {
        if (initialScrollDone && imeBottom > 0 && followEnd) {
            listState.scrollToItem(lastItemIndex, Int.MAX_VALUE)
        }
    }
    // #fix-scroll: chegar ao fim (arrasto/fling/pílula) reata o followEnd.
    // A posição salva de uma aba anterior é respeitada porque só age quando
    // o usuário realmente está no fim.
    LaunchedEffect(atBottom, listState.isScrollInProgress) {
        if (atBottom && !listState.isScrollInProgress) {
            unseenCount = 0
            followEnd = true
        }
    }
    dl.host(scope)

    fun doSend(text: String) {
        if (text.isBlank()) return
        if (busy) {
            scope.launch { snack.showSnackbar("Aguarde a resposta…") }
            return
        }
        // Enviar texto enquanto o PTT grava encerraria em turno duplo;
        // cancelar a escuta é mais seguro e previsível.
        if (pttState != null &&
            (pttState == PttState.Starting ||
                pttState == PttState.Listening ||
                pttState == PttState.Transcribing)
        ) {
            onPttCancel()
        }
        if (ttsSpeaking) vm.stopSpeaking()
        // #26-fix-c: com edição pendente, o envio substitui a pergunta antiga
        // (desativa ela + resposta) em vez de virar mais uma mensagem.
        val editId = editingMessageId
        if (editId != null) {
            vm.editUserMessage(editId, editingMessageAt, text)
        } else {
            vm.send(text)
        }
        editingMessageId = null
        editingMessageAt = 0L
        input = ""
    }

    // T1 (chat minimalista): sugestões do olá só até a primeira mensagem do
    // usuário (regra pura em shouldShowSuggestions, testável sem Compose).
    val showSuggestions = shouldShowSuggestions(
        hasUserMessage = messages.any { it.fromMe },
        inputBlank = input.isBlank(),
    )
    val proposalPending = hasPendingProposal(
        proposal = proposal,
        structureProposal = structureProposal,
        noteStructureProposal = noteStructureProposal,
        multiProposal = multiProposal,
    )
    val simpleGuidance = simpleModeGuidance(
        simpleMode = simpleMode,
        sourcesBlocked = sourcesNeeded != null || showSetupBanner,
        hasError = runState is ChatRunState.Error,
        hasProposal = proposalPending,
        isGenerating = busy,
        hasNextStep = nextStep != null,
        isEmptyConversation = messages.isEmpty(),
    )

    Scaffold(
        // Deixa a textura global aparecer atrás das bolhas/cards do chat.
        containerColor = Color.Transparent,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.surface,
                ),
                navigationIcon = {
                    when {
                        !embedded -> IconButton(onClick = onBack) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, "Voltar")
                        }
                        onBackToWalkie != null -> IconButton(onClick = onBackToWalkie) {
                            Icon(
                                Icons.AutoMirrored.Filled.ArrowBack,
                                "Voltar ao walkie",
                            )
                        }
                    }
                },
                title = {
                    // 3.4: o fio é da nota; o foco vive no chip (não no título).
                    Text(
                        noteTitle.ifBlank { "Copilot" },
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.titleMedium,
                    )
                },
                actions = {
                    Box {
                        FocusChip(
                            whole = focusMode == FocusMode.WHOLE,
                            sectionIndex = guideIndex.takeIf { it >= 0 }?.plus(1),
                            sectionTotal = guideSections.size,
                            onClick = { focusMenuOpen = true },
                        )
                        DropdownMenu(
                            expanded = focusMenuOpen,
                            onDismissRequest = { focusMenuOpen = false },
                        ) {
                            DropdownMenuItem(
                                text = {
                                    Text(
                                        if (focusMode == FocusMode.WHOLE) "✓ Discurso inteiro"
                                        else "Discurso inteiro"
                                    )
                                },
                                onClick = {
                                    focusMenuOpen = false
                                    vm.selectWholeFocus()
                                },
                            )
                            guideSections.forEachIndexed { i, section ->
                                DropdownMenuItem(
                                    text = {
                                        Column {
                                            Text(
                                                (if (focusMode == FocusMode.SECTION &&
                                                        chatScope == section.id
                                                    ) "✓ " else "") +
                                                    "Tópico ${i + 1}/${guideSections.size} · ${section.title}",
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis,
                                            )
                                            Text(
                                                "${section.minutes} min",
                                                style = MaterialTheme.typography.labelSmall,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            )
                                        }
                                    },
                                    onClick = {
                                        focusMenuOpen = false
                                        vm.selectFocusSection(section.id)
                                    },
                                )
                            }
                        }
                    }
                    if (embedded && onOpenNote != null) {
                        IconButton(onClick = onOpenNote) {
                            Icon(Icons.Default.OpenInNew, "Abrir nota")
                        }
                    }
                    Box {
                        IconButton(onClick = { topMenuOpen = true }) {
                            Icon(Icons.Default.MoreVert, "Mais opções")
                        }
                        DropdownMenu(
                            expanded = topMenuOpen,
                            onDismissRequest = { topMenuOpen = false },
                        ) {
                            if (simpleMode && !showAdvancedOptions) {
                                DropdownMenuItem(
                                    text = { Text("Opções avançadas") },
                                    onClick = { showAdvancedOptions = true },
                                )
                            }
                            if (!simpleMode || showAdvancedOptions) {
                                DropdownMenuItem(
                                    text = {
                                        Column {
                                            Text("Transformar seleção em card")
                                            if (!canTransformSelection) {
                                                Text(
                                                    "Selecione um texto no editor primeiro.",
                                                    style = MaterialTheme.typography.labelSmall,
                                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                                )
                                            }
                                        }
                                    },
                                    enabled = canTransformSelection,
                                    onClick = {
                                        topMenuOpen = false
                                        vm.transformSelectionToCard()
                                    },
                                )
                            }
                            DropdownMenuItem(
                                modifier = Modifier.semantics {
                                    role = Role.Switch
                                    toggleableState = ToggleableState(simpleMode)
                                },
                                text = {
                                    Row(
                                        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                                    ) {
                                        Text("Modo simples")
                                        Switch(
                                            checked = simpleMode,
                                            onCheckedChange = null,
                                        )
                                    }
                                },
                                onClick = {
                                    topMenuOpen = false
                                    vm.setSimpleMode(!simpleMode)
                                },
                            )
                            if (vm.currentNoteId != null) {
                                DropdownMenuItem(
                                    text = { Text("Memória do Mentor") },
                                    onClick = {
                                        topMenuOpen = false
                                        showDecisionMemory = true
                                    },
                                )
                            }
                            DropdownMenuItem(
                                text = {
                                    Text(
                                        "Limpar conversa",
                                        color = MaterialTheme.colorScheme.error,
                                    )
                                },
                                onClick = {
                                    topMenuOpen = false
                                    confirmClear = true
                                },
                            )
                        }
                    }
                },
            )
        },
        snackbarHost = { SnackbarHost(snack) },
        bottomBar = {
            Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp)) {
                if (showSuggestions) {
                    // Atalhos da F15 + ações locais do app. Todos chamam o MESMO
                    // doSend: nenhum atalho tem prompt próprio (§9 F15).
                    val allLocal = localSuggestionTexts(outlineInfo != null)
                    val compact = simpleMode && !showAllShortcuts
                    val plan = if (compact) {
                        simpleModeShortcutPlan(vm.quickActions, allLocal)
                    } else {
                        null
                    }
                    ChatQuickActions(
                        quickActions = plan?.quickActions ?: vm.quickActions,
                        localActions = plan?.localActions ?: allLocal,
                        onPick = { doSend(it) },
                        onAttach = { showAttach = true },
                        onPrefill = { input = it; composerFocus.requestFocus() },
                        onShowAll = if (plan?.hasMore == true) {
                            { showAllShortcuts = true }
                        } else {
                            null
                        },
                        largeTouchTargets = simpleMode,
                        showLocalNeeds = plan?.showLocalNeeds ?: true,
                        showAttach = plan?.showAttach ?: allLocal.isEmpty(),
                        needsAtEnd = compact,
                    )
                    Spacer(Modifier.height(6.dp))
                }
                // Fatia 4: sugestão de próximo passo — confirmação explícita.
                val suggestion = nextStep
                val showNextStep = if (simpleMode) {
                    simpleGuidance.kind == SimpleGuidanceKind.NEXT_STEP
                } else {
                    true
                }
                if (suggestion != null && !busy && showNextStep) {
                    NextStepCard(
                        suggestion = suggestion,
                        onAction = { action ->
                            vm.dismissNextStepSuggestion()
                            when (action) {
                                is ResolvedChatNav.DevelopCurrent ->
                                    vm.send("Desenvolva este ponto")
                                else -> onNavigate(action)
                            }
                        },
                        onDismiss = vm::dismissNextStepSuggestion,
                    )
                    Spacer(Modifier.height(6.dp))
                }
                // #25-fix-a: pílula "N novas" ACIMA do composer (C2) — não
                // flutua sobre a lista; o texto nunca fica coberto. Aparece
                // também durante a geração (busy) para não deixar o usuário
                // sem indicador enquanto o parcial cresce.
                AnimatedVisibility(
                    visible = unseenCount > 0,
                    enter = fadeIn(tween(pillMotion)) +
                        slideInVertically(tween(pillMotion)) { it / 2 },
                    exit = fadeOut(tween(pillMotion)) +
                        slideOutVertically(tween(pillMotion)) { it / 2 },
                ) {
                    Column {
                        Row(
                            Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.Center,
                        ) {
                            androidx.compose.material3.FilledTonalButton(
                                onClick = {
                                    unseenCount = 0
                                    followEnd = true
                                    scope.launch { listState.animateScrollToItem(lastItemIndex) }
                                },
                                modifier = Modifier.semantics {
                                    liveRegion = LiveRegionMode.Polite
                                    contentDescription = unseenAnnouncement(pillCount)
                                },
                            ) {
                                Text(
                                    if (pillCount == 1) {
                                        "Nova mensagem ↓"
                                    } else {
                                        "$pillCount novas ↓"
                                    }
                                )
                            }
                        }
                        Spacer(Modifier.height(6.dp))
                    }
                }
                // #26-fix-c: aviso de edição pendente — enviar substitui a
                // pergunta antiga; "Cancelar" descarta a edição.
                if (editingMessageId != null) {
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.Center,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            "Editando pergunta",
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.secondary,
                        )
                        androidx.compose.material3.TextButton(onClick = {
                            editingMessageId = null
                            editingMessageAt = 0L
                            input = ""
                        }) { Text("Cancelar") }
                    }
                    Spacer(Modifier.height(2.dp))
                }
                sourcesNeeded?.let { needed ->
                    SourcesNeededCard(
                        needed = needed,
                        context = ctx,
                        scope = scope,
                        downloadCtl = dl,
                        onOpenLibrary = onOpenLibrary,
                        onOpenEditor = onOpenEditor ?: onBack,
                        onReindex = { vm.reindexSourcesNeeded() },
                        onRefresh = { vm.refreshSourcesNeeded() },
                        onContinue = { vm.continueWithoutSources() },
                    )
                    Spacer(Modifier.height(4.dp))
                }
                ChatPromptBar(
                    input = input,
                    onInput = { input = it },
                    busy = busy,
                    onSend = { doSend(input) },
                    onStop = vm::stopGeneration,
                    onAttach = { showAttach = true },
                    pttState = pttState,
                    pttPartial = pttPartial,
                    pttChoice = pttChoice,
                    onPttPress = pttPressChecked,
                    onPttRelease = onPttRelease,
                    onPttCancel = onPttCancel,
                    voiceState = voiceState,
                    voiceSeconds = voiceSeconds,
                    ttsSpeaking = ttsSpeaking,
                    onVoice = {
                        if (ctx.checkSelfPermission(Manifest.permission.RECORD_AUDIO) ==
                            PackageManager.PERMISSION_GRANTED
                        ) {
                            vm.startVoiceInput()
                        } else {
                            micPermission.launch(Manifest.permission.RECORD_AUDIO)
                        }
                    },
                    onVoiceFinish = { vm.finishVoiceInput() },
                    onVoiceCancel = { vm.cancelVoiceInput() },
                    thinkingMode = thinkingMode,
                    onToggleThinking = vm::toggleThinkingMode,
                    focusRequester = composerFocus,
                )
                // T1 (chat minimalista): caption removida (redundante com o banner).
                Spacer(Modifier.height(4.dp))
            }
        }
    ) { pad ->
        Box(Modifier.fillMaxSize().padding(pad)) {
            Column(Modifier.fillMaxSize()) {
                // Onboarding F2a: banner de setup (fora do scroll da conversa).
                // T2: só antes do 1º uso (combinado no VM).
                val r = readiness
                if (showSetupBanner && r != null) {
                    SetupBanner(
                        readiness = r,
                        onImportOutline = { showAttach = true },
                        onPaste = { showAttach = true },
                        onDownloadBases = { doSend("bases") },
                        onDismiss = { vm.dismissSetupBanner() },
                    )
                }
                // Fatia 5: linha de contexto de prática (só no Assistente).
                practiceContext?.let { PracticeContextStrip(it) }
                // #25-fix-c: a antiga Row GuideBar+FocusChip foi unificada na
                // TopAppBar (título + N/M + chip). Navegação agora é por swipe.
                // #25-fix-c: swipe horizontal navega entre seções (só em SECTION;
                // guardas de limite evitam postar "Não há próxima/anterior").
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .pointerInput(focusMode, guideIndex, guideSections.size) {
                            if (focusMode != FocusMode.SECTION) return@pointerInput
                            val threshold = 120.dp.toPx()
                            var totalDrag = 0f
                            detectHorizontalDragGestures(
                                onDragStart = { totalDrag = 0f },
                                onHorizontalDrag = { _, dragAmount -> totalDrag += dragAmount },
                                onDragEnd = {
                                    when (swipeTarget(totalDrag, threshold)) {
                                        SwipeAction.Next ->
                                            if (guideIndex < guideSections.size - 1) vm.nextSection()
                                        SwipeAction.Previous ->
                                            if (guideIndex > 0) vm.previousSection()
                                        SwipeAction.None -> Unit
                                    }
                                    totalDrag = 0f
                                },
                                onDragCancel = { totalDrag = 0f },
                            )
                        },
                ) {
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp),
                    verticalArrangement = Arrangement.spacedBy(24.dp)
                ) {
                    // Rótulo de contexto: o bloco em foco, sem o usuário digitar id (§13).
                    if (messages.isNotEmpty()) {
                        item(key = "ctx") {
                            Text(
                                "Contexto: $contextText",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.secondary
                            )
                        }
                    }
                    // 3.4: o fio é único por nota; o vazio é da nota inteira.
                    if (messages.isEmpty()) {
                        item(key = "thread-empty") {
                            AnimatedContent(
                                targetState = scopeLoading,
                                transitionSpec = {
                                    if (cardMotion == 0) {
                                        EnterTransition.None togetherWith ExitTransition.None
                                    } else {
                                        fadeIn(tween(cardMotion)) togetherWith
                                            fadeOut(tween(cardMotion))
                                    }
                                },
                                label = "thread-empty",
                            ) { loading ->
                                if (loading) {
                                    ScopeSkeleton()
                                } else if (simpleMode) {
                                    when (simpleGuidance.kind) {
                                        SimpleGuidanceKind.EMPTY -> SimpleModeEmptyState(
                                            onStartTopic = {
                                                input = "Quero preparar um tópico: "
                                                composerFocus.requestFocus()
                                            },
                                            onImproveText = {
                                                input = "Quero melhorar meu texto: "
                                                composerFocus.requestFocus()
                                            },
                                            onShowShortcuts = { showAllShortcuts = true },
                                        )
                                        SimpleGuidanceKind.SOURCES_BLOCKED,
                                        SimpleGuidanceKind.ERROR,
                                        SimpleGuidanceKind.PROPOSAL,
                                        SimpleGuidanceKind.GENERATING,
                                        SimpleGuidanceKind.NEXT_STEP -> Text(
                                            "Siga a orientação acima para continuar.",
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.secondary,
                                        )
                                        SimpleGuidanceKind.NONE -> Text(
                                            "Escreva sua pergunta ou escolha um atalho abaixo.",
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.secondary,
                                        )
                                    }
                                } else {
                                    val focus = when {
                                        focusMode == FocusMode.WHOLE -> "Discurso inteiro"
                                        guideCurrent != null -> "Tópico: ${guideCurrent.title}"
                                        else -> "Tópico"
                                    }
                                    Text(
                                        "Converse sobre este discurso. Foco atual: $focus. " +
                                            "Peça para desenvolver o bloco ou pergunte sobre a " +
                                            "coerência da nota inteira.",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.secondary
                                    )
                                }
                            }
                        }
                    }
                    messages.forEach { m ->
                        // UX-2.3: enquanto o turno ativo está visível, a resposta
                        // persistida do MESMO turno (mesmo turnId) não renderiza
                        // em paralelo — evita chave duplicada no LazyColumn quando
                        // o Room chega antes do DONE (ou em qualquer ordem).
                        if (showActiveTurn && !m.fromMe &&
                            m.turnId.isNotBlank() && m.turnId == activeTurn?.turnId
                        ) {
                            return@forEach
                        }
                        // M1: a resposta final assume a key do turno; o item
                        // de streaming usa a MESMA key e sai no mesmo frame.
                        val messageKey = if (!m.fromMe && m.turnId.isNotBlank()) {
                            "turn-${m.turnId}"
                        } else {
                            m.id
                        }
                        item(key = messageKey) {
                            if (m.cancelled) {
                                Column {
                                    val cancelledIndex = m.sectionId?.let { id ->
                                        guideSections.indexOfFirst { it.id == id }
                                    } ?: -1
                                    MessageFocusTag(
                                        label = when {
                                            m.sectionId == null -> "Discurso inteiro"
                                            cancelledIndex >= 0 -> "Tópico ${cancelledIndex + 1}"
                                            else -> "Tópico"
                                        },
                                        fromMe = m.fromMe,
                                    )
                                    PersistedCancelledItem(
                                        item = m,
                                        onRetry = vm::retry,
                                        onDismiss = { vm.dismissCancelled(m.id) },
                                    )
                                }
                            } else {
                            // T5: entrada com fade sutil (~300ms) + placement.
                            Box(
                                Modifier.animateItem(
                                    fadeInSpec = tween(streamFade),
                                    fadeOutSpec = tween(streamFade)
                                )
                            ) {
                                Column {
                                    val messageFocusIndex = m.sectionId?.let { id ->
                                        guideSections.indexOfFirst { it.id == id }
                                    } ?: -1
                                    MessageFocusTag(
                                        label = when {
                                            m.sectionId == null -> "Discurso inteiro"
                                            messageFocusIndex >= 0 -> "Tópico ${messageFocusIndex + 1}"
                                            else -> "Tópico"
                                        },
                                        fromMe = m.fromMe,
                                    )
                                    val turnReasoning = activeTurn?.takeIf {
                                        !m.fromMe && it.turnId == m.turnId &&
                                            it.reasoningText.isNotBlank()
                                    }
                                    if (turnReasoning != null) {
                                        TurnReasoningHeader(turnReasoning)
                                    } else if (!m.fromMe && m.reasoningSeconds > 0) {
                                        PersistedReasoningHeader(m.reasoningSeconds)
                                    }
                                    MessageBubble(
                                        item = m, vm = vm, dl = dl, ctx = ctx, scope = scope,
                                        destinations = destinations, sectionBusy = sectionBusy,
                                        liveSections = outlineSections,
                                        merges = merges, draft = draft,
                                        onOpenLibrary = onOpenLibrary,
                                        onNavigate = onNavigate,
                                        onOpenNote = onOpenNote ?: onOpenEditor,
                                        onAttachS34 = { showAttach = true },
                                        onOpenBibleReference = onOpenBibleReference,
                                        onOpenPublicationReference = onOpenPublicationReference,
                                        onOpenReference = onOpenReference,
                                        // #26-fix-c: preenche o composer e marca a
                                        // pergunta — o envio substitui a antiga.
                                        onEdit = { edited ->
                                            editingMessageId = edited.id
                                            editingMessageAt = edited.createdAt
                                            input = edited.text
                                            composerFocus.requestFocus()
                                        },
                                        // #22-fix (P2): o ⋮ vive DENTRO do item da
                                        // mensagem (canto superior direito) — sem
                                        // linha própria no LazyColumn.
                                        actions = { mod ->
                                            MessageActions(
                                                m, vm, hasScope = chatScope != null,
                                                ttsReady = ttsReady && !voiceActive,
                                                speaking = speakingId == m.id,
                                                onSpeak = {
                                                    speakingId = m.id
                                                    vm.speakMessage(m.text)
                                                },
                                                onStopSpeak = { vm.stopSpeaking() },
                                                onClearConversation = { confirmClear = true },
                                                modifier = mod,
                                            )
                                        },
                                    )
                                }
                            }
                            }
                        }
                    }
                    // Fontes e apoio: proveniência + fontes do ponto no MESMO
                    // disclosure recolhível; o card antigo saiu do composer.
                    if (evidence.isNotEmpty() || focusSources != null) {
                        item(key = "prov") {
                            ProvenanceDisclosure(
                                evidence = evidence,
                                summary = evidenceSummary,
                                focusSources = focusSources,
                                onReanalyze = { vm.reanalyzeFocusSources() },
                                busy = busy,
                            )
                        }
                    }
                    // Fase 18 §21: proposta F5 — texto novo em preview formatado
                    // (#26-fix: sem ANTES; botão adaptativo).
                    val prop = proposal
                    if (prop != null) {
                        item(key = "proposal") {
                            Box(Modifier.animateItem(
                                    fadeInSpec = tween(cardMotion),
                                    fadeOutSpec = tween(cardMotion),
                                )) {
                                ProposalCard(prop, vm, sectionContentHtml = prop.sectionContentHtml)
                            }
                        }
                    }
                    // FALTA-2: proposta de ESTRUTURA da seção (coexiste com a de texto).
                    structureProposal?.let { sp ->
                        item(key = "structure-proposal") {
                            Box(Modifier.animateItem(
                                    fadeInSpec = tween(cardMotion),
                                    fadeOutSpec = tween(cardMotion),
                                )) {
                                StructureProposalCard(sp, vm)
                            }
                        }
                    }
                    // F5d (Modo B): opções/ângulos — acima do cartão de
                    // aplicação (a escolha alimenta o fluxo do #5b).
                    multiProposal?.let { mp ->
                        item(key = "multi-proposal") {
                            Box(Modifier.animateItem(
                                    fadeInSpec = tween(cardMotion),
                                    fadeOutSpec = tween(cardMotion),
                                )) {
                                MultiProposalCard(mp, vm)
                            }
                        }
                    }
                    // F5b (Modo C): proposta de estrutura da nota inteira.
                    noteStructureProposal?.let { nsp ->
                        item(key = "note-structure-proposal") {
                            Box(Modifier.animateItem(
                                    fadeInSpec = tween(cardMotion),
                                    fadeOutSpec = tween(cardMotion),
                                )) {
                                NoteStructureProposalCard(nsp, vm)
                            }
                        }
                    }
                    // #15d-escopo: card discreto — vincular publicações quando
                    // o RAG falhou por escopo (não bloqueia; 1× por sessão).
                    if (scopeSuggestion) {
                        item(key = "scope-suggestion") {
                            Box(Modifier.animateItem(
                                    fadeInSpec = tween(cardMotion),
                                    fadeOutSpec = tween(cardMotion),
                                )) {
                                ScopeSuggestionCard(
                                    onOpenLibrary = {
                                        vm.dismissScopeSuggestion()
                                        onOpenLibrary()
                                    },
                                    onDismiss = { vm.dismissScopeSuggestion() },
                                )
                            }
                        }
                    }
                    // M1: um item por turno. O fallback antigo só roda quando
                    // não há estado de turno (fluxos legados/fora do send).
                    if (activeTurn == null) {
                        val partialShown = cleanedPartial.isNotBlank()
                        val reasoningShown = localReasoning.isNotBlank()
                        val liveVisible = partialShown || reasoningShown
                        when (val s = runState) {
                            is ChatRunState.Sending, is ChatRunState.Generating -> {
                                if (!liveVisible) {
                                    item {
                                        val retry = localRetry
                                        when {
                                            retry != null -> Text(
                                                retry,
                                                style = MaterialTheme.typography.labelMedium,
                                                color = MaterialTheme.colorScheme.secondary,
                                            )
                                            localPhase == LocalPhase.LoadingModel -> Text(
                                                "Carregando modelo…",
                                                style = MaterialTheme.typography.labelMedium,
                                                color = MaterialTheme.colorScheme.secondary,
                                            )
                                            localPhase == LocalPhase.ReadingSources -> Text(
                                                "Lendo as fontes…",
                                                style = MaterialTheme.typography.labelMedium,
                                                color = MaterialTheme.colorScheme.secondary,
                                            )
                                            else -> TypingIndicator()
                                        }
                                    }
                                }
                            }
                            is ChatRunState.Error -> if (showStandaloneError) {
                                item {
                                    ChatErrorRow(s.message, onDismiss = vm::dismissError, onRetry = vm::retry)
                                }
                            }
                            is ChatRunState.Cancelled -> if (showStandaloneError) {
                                item {
                                    ChatErrorRow(s.message, onDismiss = vm::dismissError, onRetry = vm::retry)
                                }
                            }
                            else -> Unit
                        }
                        if (liveVisible) {
                            item(key = "streaming") {
                                LegacyStreamingItem(
                                    partial = cleanedPartial,
                                    reasoning = localReasoning,
                                    reasoningDone = reasoningDone,
                                    reasoningExpanded = reasoningExpanded,
                                    onToggleReasoning = {
                                        reasoningExpanded = !reasoningExpanded
                                    },
                                )
                            }
                        }
                    } else if (showActiveTurn) {
                        val turn = activeTurn!!
                        item(key = "turn-${turn.turnId}") {
                            val finalId = turn.finalMessageId
                            val showFinal = turn.phase == TurnPhase.DONE && finalId != null
                            // M2b — TalkBack dos estados, inclusive "Resultado
                            // pronto" no handoff. ERROR fica só com o ChatErrorRow.
                            turnStatusAnnouncement(turn.phase)?.let { announcement ->
                                Box(
                                    Modifier
                                        .size(1.dp)
                                        .semantics {
                                            liveRegion = LiveRegionMode.Polite
                                            contentDescription = announcement
                                        },
                                )
                            }
                            val focusLabel = when {
                                chatScope == null -> "Discurso inteiro"
                                else -> {
                                    val idx = guideSections.indexOfFirst { it.id == chatScope }
                                    if (idx >= 0) "Tópico ${idx + 1}" else "Tópico"
                                }
                            }
                            // Handoff direto: sem crossfade/size animation entre
                            // o turno vivo e a mensagem final. O texto já está
                            // completo no DONE; animar a altura fazia a primeira
                            // linha pular quando BT/foco/card entravam.
                            if (showFinal && finalId != null) {
                                // Handoff sem buraco: o synthetic usa o mesmo
                                // messageId/turnId que a linha do Room terá.
                                val synthetic = CopilotViewModel.ChatItem(
                                    id = finalId,
                                    fromMe = false,
                                    kind = "text",
                                    text = turn.finalText,
                                    sectionId = chatScope,
                                    createdAt = turn.startedAt,
                                    turnId = turn.turnId,
                                )
                                Column {
                                    MessageFocusTag(label = focusLabel, fromMe = false)
                                    TurnReasoningHeader(turn)
                                    MessageBubble(
                                        item = synthetic,
                                        vm = vm,
                                        dl = dl,
                                        ctx = ctx,
                                        scope = scope,
                                        destinations = destinations,
                                        sectionBusy = sectionBusy,
                                        liveSections = outlineSections,
                                        merges = merges,
                                        draft = draft,
                                        onOpenLibrary = onOpenLibrary,
                                        onNavigate = onNavigate,
                                        onOpenNote = onOpenNote ?: onOpenEditor,
                                        onAttachS34 = { showAttach = true },
                                        onOpenBibleReference = onOpenBibleReference
                                            ?.takeIf { turn.phase == TurnPhase.DONE },
                                        onOpenPublicationReference = onOpenPublicationReference
                                            ?.takeIf { turn.phase == TurnPhase.DONE },
                                        onOpenReference = onOpenReference
                                            ?.takeIf { turn.phase == TurnPhase.DONE },
                                    )
                                }
                            } else {
                                TurnLiveItem(
                                    turn = turn,
                                    localPhase = localPhase,
                                    localRetry = localRetry,
                                    focusLabel = focusLabel,
                                    onRetry = vm::retry,
                                    onDismiss = vm::dismissError,
                                )
                            }
                        }
                    }
                }
                } // Box do swipe (#25-fix-c)
            }
        }
    }

    if (showAttach) {
        AttachSheet(
            onDismiss = { showAttach = false },
            onImport = {
                showAttach = false
                outlinePicker.launch(OUTLINE_MIMES)
            },
            onPaste = { showAttach = false; showPasteSheet = true },
            // T3: atalho para o catálogo (Biblioteca abre com a seção no topo).
            onPublications = { showAttach = false; onOpenLibrary() },
            // T2: vincular publicação do acervo sem sair do chat.
            onAttachFromLibrary = { showAttach = false; showPublications = true }
        )
    }

    if (showPublications) {
        PublicationPickerSheet(vm = vm, onDismiss = { showPublications = false })
    }

    if (confirmClear) {
        AlertDialog(
            onDismissRequest = { confirmClear = false },
            title = { Text("Limpar conversa?") },
            text = {
                Text(
                    "O histórico desta conversa será apagado. As decisões " +
                        "salvas e o texto do discurso não serão alterados.",
                )
            },
            confirmButton = {
                TextButton(onClick = { confirmClear = false; vm.clearChat() }) { Text("Limpar") }
            },
            dismissButton = { TextButton(onClick = { confirmClear = false }) { Text("Cancelar") } }
        )
    }

    if (showDecisionMemory) {
        LaunchedEffect(Unit) { vm.loadDecisionMemory() }
        DecisionMemorySheet(
            state = decisionMemoryUi,
            noteTitle = noteTitle,
            onDismiss = { showDecisionMemory = false },
            onRetry = vm::loadDecisionMemory,
            onRemoveDecision = vm::removeDecision,
        )
    }

    LaunchedEffect(decisionMemoryNotice) {
        val notice = decisionMemoryNotice ?: return@LaunchedEffect
        scope.launch { snack.showSnackbar(notice) }
        vm.consumeDecisionMemoryNotice()
    }

    if (showPasteSheet) {
        PastePreviewSheet(
            request = PasteSheetRequest(
                defaultDestination = PasteDestination.CURRENT_NOTE,
                currentNoteHasSections = draftSections.isNotEmpty(),
            ),
            onDismiss = { showPasteSheet = false },
            onApply = { plan, text ->
                showPasteSheet = false
                val reviewInChat = plan.kind is PasteKind.S34 ||
                    plan.kind == PasteKind.FreeText
                // Reusa o pipeline existente: V&M aplica na nota; S34/FreeText
                // abre o draft/revisão no próprio chat.
                vm.pasteOutline(text)
                scope.launch {
                    snack.showSnackbar(
                        pasteApplyFeedback(
                            plan,
                            reviewInChat = reviewInChat,
                            currentNoteHasSections = draftSections.isNotEmpty(),
                        )
                    )
                }
            },
        )
    }

    // T2 (Mini Discurso P2): preview + fidelidade + aceitar/descartar/desfazer
    // (o mesmo pipeline do editor — gate de alucinação incluído).
    if (draftState !is com.bettertalker.app.ui.editor.DraftUiState.Idle) {
        com.bettertalker.app.ui.editor.DraftSheet(
            state = draftState,
            sections = draftSections,
            onAccept = onDraftAccept,
            onDismiss = onDraftDismiss,
            onRetry = onDraftRetry,
            onUndo = onDraftUndo,
            onNext = onDraftNext,
            onContinue = onDraftContinue,
        )
    }

    // T2 (Fase 2): prévia da estrutura ("insira tudo") antes de persistir.
    val structurePreview by vm.structurePreview.collectAsState()
    structurePreview?.let { preview ->
        StructurePreviewSheet(
            preview = preview,
            onDismiss = vm::dismissStructurePreview,
            onReplace = { vm.applyStructure(replace = true) },
            onAppend = { vm.applyStructure(replace = false) },
        )
    }

    // 1C.2.1B2C: substituição de memória, nunca de texto. O diálogo fica
    // fora do Scaffold para sobreviver à rolagem/recomposição da conversa.
    decisionSupersessionPrompt?.let { prompt ->
        DecisionSupersessionDialog(
            prompt = prompt,
            onKeepBoth = vm::keepBothDecisionSupersession,
            onReplace = vm::confirmDecisionSupersession,
            onCancel = vm::cancelDecisionSupersession,
            onRefresh = vm::refreshDecisionSupersession,
            onRetry = vm::confirmDecisionSupersession,
            onDismissOutcome = vm::dismissDecisionSupersessionOutcome,
        )
    }
}

@Composable
private fun DiagnosisBody(
    item: CopilotViewModel.ChatItem,
    onOpenSection: (DiagnosisNextStep.OpenSection) -> Unit,
    onOpenNote: () -> Unit,
    onShowSources: () -> Unit,
    onAttachS34: () -> Unit,
    onReanalyze: () -> Unit,
) {
    val report = item.diagnosis
    if (report == null) {
        Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
            Text(
                item.text.ifBlank { "Diagnóstico indisponível. Reanalise o esboço." },
                style = MaterialTheme.typography.bodyMedium,
            )
            TextButton(onClick = onReanalyze) { Text("Reanalisar") }
        }
        return
    }
    OutlineDiagnosisCard(
        report = report,
        onOpenSection = onOpenSection,
        onOpenNote = onOpenNote,
        onShowSources = onShowSources,
        onAttachS34 = onAttachS34,
        onReanalyze = onReanalyze,
    )
}

@Composable
private fun PointCoachingBody(
    item: CopilotViewModel.ChatItem,
    onOpenEditor: (PointCoachingNextStep.OpenEditor) -> Unit,
    onGenerateDraft: (Int) -> Unit,
    onReanalyze: () -> Unit,
) {
    val report = item.coaching
    if (report == null) {
        Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
            Text(
                item.text.ifBlank { "Mentoria indisponível. Reanalise o ponto." },
                style = MaterialTheme.typography.bodyMedium,
            )
            TextButton(onClick = onReanalyze) { Text("Reanalisar") }
        }
        return
    }
    PointCoachingCard(
        report = report,
        onOpenEditor = onOpenEditor,
        onGenerateDraft = onGenerateDraft,
        onReanalyze = onReanalyze,
    )
}

@Composable
private fun PointReviewBody(
    item: CopilotViewModel.ChatItem,
    onOpenEditor: (PointReviewNextStep.OpenEditor) -> Unit,
    onReanalyze: () -> Unit,
) {
    val report = item.review
    if (report == null) {
        Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
            Text(
                item.text.ifBlank { "Revisão indisponível. Reanalise o ponto." },
                style = MaterialTheme.typography.bodyMedium,
            )
            TextButton(onClick = onReanalyze) { Text("Reanalisar") }
        }
        return
    }
    PointReviewCard(
        report = report,
        onOpenEditor = onOpenEditor,
        onReanalyze = onReanalyze,
    )
}

@Composable
private fun MessageBubble(
    item: CopilotViewModel.ChatItem,
    vm: CopilotViewModel,
    dl: DownloadCtl,
    ctx: android.content.Context,
    scope: kotlinx.coroutines.CoroutineScope,
    destinations: List<InsertDestination>,
    sectionBusy: String?,
    liveSections: List<OutlineSection>,
    merges: List<com.bettertalker.app.data.util.PastedOutlineAnalyzer.MergeSuggestion>,
    draft: List<DraftSection>,
    onOpenLibrary: () -> Unit,
    /** #26-fix-c: "Editar pergunta" (só bolhas do usuário). */
    onEdit: ((CopilotViewModel.ChatItem) -> Unit)? = null,
    /** Fatia 4: navegação de seção vinda de cards. */
    onNavigate: (ResolvedChatNav) -> Unit = {},
    /** Mentor: abrir nota / anexar S-34 a partir do diagnóstico. */
    onOpenNote: (() -> Unit)? = null,
    onAttachS34: () -> Unit = {},
    /** UX-REF-1A2: referências bíblicas clicáveis apenas em texto terminal. */
    onOpenBibleReference: ((BibleReferenceOccurrence) -> Unit)? = null,
    /** UX-REF-1B.3-B1: referências de publicação clicáveis. */
    onOpenPublicationReference: ((PublicationDisplayLink) -> Unit)? = null,
    /** UX-REF-1D: alvo exato com âncora para o host abrir o leitor local. */
    onOpenReference: ((ReferenceTarget) -> Unit)? = null,
    /** #22-fix (P2): ações da mensagem renderizadas DENTRO do item (canto). */
    actions: (@Composable (Modifier) -> Unit)? = null,
) {
    val motion = motionMillis(CARD_MOTION_MS, rememberMotionScale())
    if (item.fromMe) {
        Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.CenterEnd) {
            Column(horizontalAlignment = Alignment.End) {
                Card(
                    shape = RoundedCornerShape(20.dp),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer),
                    modifier = Modifier.widthIn(max = 320.dp)
                ) {
                    ChatMessageText(
                        item.text,
                        Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                        onOpenBibleReference = onOpenBibleReference,
                        onOpenPublicationReference = onOpenPublicationReference,
                        onOpenReference = onOpenReference,
                    )
                }
                // #26-fix-c: ⋮ discreto da pergunta (Editar pergunta).
                if (onEdit != null) {
                    UserMessageActions(item, onEdit)
                }
            }
        }
        return
    }
    // assistente: texto corrido sem cartão, estilo ChatGPT
    Column(Modifier.fillMaxWidth()) {
        // Origem honesta: só marca quando NÃO veio do Copilot remoto.
        if (item.origin == MessageOrigin.LOCAL) {
            Text(
                "Resposta local",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.secondary
            )
        }
        when (item.kind) {
            "ideas" -> IdeasBody(item, vm, destinations)
            "refs" -> RefsBody(vm, dl, ctx, scope, item.text, item.detectedJson)
            "bases" -> BasesBody(item, dl, ctx, onOpenLibrary)
            "sections" -> SectionsBody(item, vm, sectionBusy, liveSections)
            "draft" -> DraftBody(item, vm, draft, merges)
            "diagnosis" -> DiagnosisBody(
                item = item,
                onOpenSection = { step ->
                    onNavigate(
                        ResolvedChatNav.OpenSection(
                            sectionId = step.sectionId,
                            title = step.title,
                            sectionNumber = step.sectionNumber,
                        )
                    )
                },
                onOpenNote = { (onOpenNote ?: onOpenLibrary)() },
                onShowSources = { vm.showDiagnosisSources() },
                onAttachS34 = onAttachS34,
                onReanalyze = { vm.reanalyzeOutlineDiagnosis() },
            )
            "coaching" -> PointCoachingBody(
                item = item,
                onOpenEditor = { step ->
                    onNavigate(
                        ResolvedChatNav.OpenSection(
                            sectionId = step.sectionId,
                            title = step.title,
                            sectionNumber = step.sectionNumber,
                        )
                    )
                },
                onGenerateDraft = { number -> vm.send("Desenvolva o ponto $number") },
                onReanalyze = {
                    item.coaching?.let { vm.reanalyzePointCoaching(it.sectionId) }
                },
            )
            "review" -> PointReviewBody(
                item = item,
                onOpenEditor = { step ->
                    onNavigate(
                        ResolvedChatNav.OpenSection(
                            sectionId = step.sectionId,
                            title = step.title,
                            sectionNumber = step.sectionNumber,
                        )
                    )
                },
                onReanalyze = {
                    item.review?.let { vm.reanalyzePointReview(it.sectionId) }
                },
            )
            else -> Surface(
                color = MaterialTheme.colorScheme.surface,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 4.dp),
            ) {
                Column(
                    Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 12.dp)
                ) {
                    val card = item.cardPayload
                    // #22-fix (P1): selo "BT · " inline no primeiro bloco —
                    // sem coluna de avatar (texto em x=0).
                    ChatMessageText(
                        item.text,
                        Modifier.fillMaxWidth(),
                        // Card-first: o botão legado "Usar no card" só existe
                        // quando não há payload de card; as ações novas ficam
                        // logo abaixo do bloco do card, antes da conversa.
                        onUseInCard = if (card == null) {
                            { text -> vm.insertEligibleTextIntoScope(item.id, text) }
                        } else {
                            null
                        },
                        leadingMark = assistantInlineMark(),
                        onOpenBibleReference = onOpenBibleReference,
                        onOpenPublicationReference = onOpenPublicationReference,
                        onOpenReference = onOpenReference,
                        cardActions = if (card != null) {
                            {
                                // M2a: card aninhado entra com fade + expand
                                // (nunca `animateItem`, que é só para itens da lista).
                                AnimatedVisibility(
                                    visible = true,
                                    enter = fadeIn(tween(motion)) + expandVertically(tween(motion)),
                                    exit = fadeOut(tween(motion)) + shrinkVertically(tween(motion)),
                                ) {
                                    CardFirstActions(
                                        item = item,
                                        card = card,
                                        vm = vm,
                                        destinations = destinations,
                                    )
                                }
                            }
                        } else {
                            null
                        },
                    )
                // #17-fix: tempo de resposta sob a bolha (payload; sem schema).
                item.durationMs?.let { ms ->
                    if (ms > 0) {
                        Text(
                            "pensou ${"%.1f".format(ms / 1000.0)}s",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(top = 2.dp),
                        )
                    }
                }
                // #ui-polish (Continuar gerando): resposta cortada por
                // limite de tokens — estende a MESMA bolha.
                AnimatedVisibility(
                    visible = item.isTruncated,
                    enter = fadeIn(tween(motion)) + expandVertically(tween(motion)),
                    exit = fadeOut(tween(motion)) + shrinkVertically(tween(motion)),
                ) {
                    TextButton(
                        onClick = { vm.continueGeneration(item.id) },
                        contentPadding = androidx.compose.foundation.layout.PaddingValues(0.dp),
                    ) {
                        Text("Continuar gerando", style = MaterialTheme.typography.labelMedium)
                    }
                }
                // #26-fix-c (UI): ações rápidas ABAIXO da resposta (estilo
                // DeepSeek) — 1 toque, sem abrir menu.
                    if (hasMessageActions(item) && actions != null) {
                        actions(Modifier.padding(top = 2.dp))
                    }
                }
            }
        }
    }
}

/**
 * #26-fix-c (UI): "Pensando…" animado — três pontos pulsando em sequência
 * até o primeiro token chegar (aí o texto parcial substitui o indicador).
 */
@Composable
private fun TypingIndicator(modifier: Modifier = Modifier) {
    val reduced = rememberMotionScale() <= 0f
    val transition = rememberInfiniteTransition(label = "typing")
    Row(
        modifier = modifier.semantics { contentDescription = "Copilot está escrevendo…" },
        horizontalArrangement = Arrangement.spacedBy(5.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        repeat(3) { i ->
            // Reduced motion: sem animação infinita (não agenda frames).
            val alpha = if (reduced) 1f else {
                val a by transition.animateFloat(
                    initialValue = 0.2f,
                    targetValue = 1f,
                    animationSpec = infiniteRepeatable(
                        animation = tween(600, delayMillis = i * 160, easing = LinearEasing),
                        repeatMode = RepeatMode.Reverse,
                    ),
                    label = "dot$i",
                )
                a
            }
            Box(
                Modifier
                    .size(7.dp)
                    .clip(CircleShape)
                    .background(MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = alpha))
            )
        }
    }
}

/**
 * #reasoning-ui: bloco transitório de raciocínio ("Pensando…").
 *
 * Colapsado por padrão; o usuário expande tocando no cabeçalho. O chamador
 * auto-colapsa quando o `content` começa e esconde o bloco depois de 2 s.
 * Nunca persiste: `LocalProgress.reasoningText` é limpo ao fim do turno.
 */
@Composable
private fun ReasoningSection(
    text: String,
    completed: Boolean,
    expanded: Boolean,
    onToggle: () -> Unit,
    modifier: Modifier = Modifier,
    label: String = "Pensando…",
) {
    val scale = rememberMotionScale()
    val motion = motionMillis(REASONING_MOTION_MS, scale)
    val transition = rememberInfiniteTransition(label = "reasoning")
    // Reduced motion: sem animação infinita (não agenda frames).
    val pulse = if (scale <= 0f) 1f else {
        val p by transition.animateFloat(
            initialValue = 0.55f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(
                animation = tween(900, easing = LinearEasing),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "reasoningPulse",
        )
        p
    }
    val alpha = if (completed) 1f else pulse
    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp),
        color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = CONTENT_BLOCK_ALPHA),
    ) {
        Column(
            Modifier
                .animateContentSize(tween(motion))
                .padding(12.dp)
        ) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .clickable(
                        onClickLabel = if (expanded) "Recolher raciocínio" else "Expandir raciocínio",
                        onClick = onToggle,
                    ),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(
                    Icons.Default.Psychology,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = alpha),
                    modifier = Modifier.size(18.dp),
                )
                Spacer(Modifier.width(8.dp))
                Text(
                    label,
                    style = MaterialTheme.typography.labelMedium,
                    // exp/chat-contrast (2026-10-22): com alpha até 0,4 o texto
                    // caía a 1,83:1 (sumia). O pulso fica no ícone; o texto é
                    // sempre legível.
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f),
                )
                if (completed) {
                    Icon(
                        Icons.Default.Check,
                        contentDescription = "Raciocínio concluído",
                        // exp/chat-contrast (2026-10-22): o verde fixo dava
                        // 2,74:1 no dark (paleta Cyberpunk) e o primary
                        // (amarelo) dava 1,50:1 no light — o token neutro
                        // acompanha o contraste nos dois temas.
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(16.dp),
                    )
                }
                // M2a: affordance consistente de expandir/recolher.
                Text(
                    if (expanded) "▾" else "▸",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(start = 4.dp),
                )
            }
            if (expanded) {
                Text(
                    text,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 8.dp),
                )
            }
        }
    }
}

/**
 * M1 — cabeçalho de raciocínio do turno. Durante REASONING pulsa; depois
 * colapsa em “Pensou por Xs” e permanece no item final.
 */
@Composable
private fun TurnReasoningHeader(turn: TurnUiState) {
    if (turn.reasoningText.isBlank()) return
    var expanded by remember(turn.turnId) { mutableStateOf(false) }
    val completed = turn.phase != TurnPhase.REASONING
    ReasoningSection(
        text = turn.reasoningText,
        completed = completed,
        expanded = expanded,
        onToggle = { expanded = !expanded },
        modifier = Modifier.padding(bottom = 8.dp),
        label = if (completed) {
            "Pensou por ${turn.reasoningSeconds()}s"
        } else {
            "Pensando…"
        },
    )
}

/**
 * M1 — resumo persistido de raciocínio (sem o texto, que é transitório).
 * Mantém “Pensou por Xs” depois que o turno vira mensagem do Room.
 */
@Composable
private fun PersistedReasoningHeader(seconds: Int) {
    Row(
        Modifier.padding(bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Default.Psychology,
            contentDescription = null,
            tint = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.size(16.dp),
        )
        Spacer(Modifier.width(6.dp))
        Text(
            "Pensou por ${seconds}s",
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

/**
 * M1.1 — turno cancelado persistido: parcial congelado + “Pensou por Xs”
 * + Geração parada/Retry. Não usa o MessageBubble normal (não é resposta).
 */
@Composable
private fun PersistedCancelledItem(
    item: CopilotViewModel.ChatItem,
    onRetry: () -> Unit,
    onDismiss: () -> Unit,
) {
    // M2b: o CANCELLED usa o mesmo parser de blocos do streaming; assim o
    // markdown/shell continua renderizado (e não vira um Text cru).
    val blocks = remember(item.text) { cancelledPartialBlocks(item.text) }
    Surface(
        color = MaterialTheme.colorScheme.surface,
        shape = RoundedCornerShape(12.dp),
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp),
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 12.dp),
        ) {
            if (item.reasoningSeconds > 0) {
                PersistedReasoningHeader(item.reasoningSeconds)
            }
            if (blocks.isNotEmpty()) {
                // M2b: o parcial congelado mantém o markdown/shell que tinha
                // no streaming (antes voltava a mostrar ** cru e um único
                // TextView gigante para o TalkBack).
                ChatMessageText(item.text, Modifier.fillMaxWidth())
            }
            ChatErrorRow(
                "Geração parada.",
                onDismiss = onDismiss,
                onRetry = onRetry,
            )
        }
    }
}

/**
 * M1 — um item por turno, do WAITING ao ERROR/CANCELLED. O parcial e o
 * raciocínio são o corpo deste item, não mensagens separadas.
 */
@Composable
private fun TurnLiveItem(
    turn: TurnUiState,
    localPhase: LocalPhase,
    localRetry: String?,
    focusLabel: String?,
    onRetry: () -> Unit,
    onDismiss: () -> Unit,
) {
    val partial = remember(turn.partialText) { stripInternalTags(turn.partialText) }
    val inlineMark = assistantInlineMark()
    val motion = motionMillis(TURN_CROSSFADE_MS, rememberMotionScale())
    Column(Modifier.fillMaxWidth()) {
        // Mesmo foco do handoff final: o cabeçalho já entra no streaming, então
        // o texto não desce quando a mensagem final aparece.
        focusLabel?.let { MessageFocusTag(label = it, fromMe = false) }
        // O raciocínio fica FORA da superfície, como no handoff final; assim
        // o bloco não muda de lugar quando a mensagem persistida aparece.
        if (turn.reasoningText.isNotBlank()) {
            TurnReasoningHeader(turn)
        }
        Surface(
            color = MaterialTheme.colorScheme.surface,
            shape = RoundedCornerShape(12.dp),
            modifier = Modifier
                .fillMaxWidth()
                .padding(vertical = 4.dp),
        ) {
            Column(
                Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 12.dp),
            ) {
                // M2a: cabeçalho estável — não é recriado a cada fase.
                // Crossfade só quando o GRUPO visual muda; o texto do streaming
                // cresce dentro do mesmo slot, sem animar altura por token.
                AnimatedContent(
                    targetState = turn.phase,
                    transitionSpec = {
                        if (motion == 0) {
                            ContentTransform(
                                EnterTransition.None,
                                ExitTransition.None,
                                0f,
                                null,
                            )
                        } else {
                            // Sem sizeTransform: a altura não é animada entre fases
                            // (o texto já cresce no mesmo slot).
                            ContentTransform(
                                fadeIn(tween(motion)),
                                fadeOut(tween(motion)),
                                0f,
                                null,
                            )
                        }
                    },
                    contentKey = { it.visualGroup() },
                    label = "turn-phase",
                ) { phase ->
                    when (phase) {
                        TurnPhase.WAITING, TurnPhase.REASONING -> {
                            if (partial.isNotBlank()) {
                                StreamingMarkdown(partial, showCursor = false, throttleMs = streamThrottleFor(phase), leadingMark = inlineMark)
                            } else {
                                when {
                                    localRetry != null -> Text(
                                        localRetry,
                                        style = MaterialTheme.typography.labelMedium,
                                        color = MaterialTheme.colorScheme.secondary,
                                    )
                                    localPhase == LocalPhase.LoadingModel -> Text(
                                        "Carregando modelo…",
                                        style = MaterialTheme.typography.labelMedium,
                                        color = MaterialTheme.colorScheme.secondary,
                                    )
                                    localPhase == LocalPhase.ReadingSources -> Text(
                                        "Lendo as fontes…",
                                        style = MaterialTheme.typography.labelMedium,
                                        color = MaterialTheme.colorScheme.secondary,
                                    )
                                    else -> TypingIndicator()
                                }
                            }
                        }
                        TurnPhase.STREAMING -> StreamingMarkdown(partial, showCursor = true, throttleMs = streamThrottleFor(phase), leadingMark = inlineMark)
                        TurnPhase.DONE -> {
                            if (partial.isNotBlank()) {
                                StreamingMarkdown(partial, showCursor = false, throttleMs = streamThrottleFor(phase), leadingMark = inlineMark)
                            }
                        }
                        TurnPhase.CANCELLED -> Column {
                            if (partial.isNotBlank()) {
                                StreamingMarkdown(partial, showCursor = false, throttleMs = streamThrottleFor(phase), leadingMark = inlineMark)
                            }
                            ChatErrorRow(
                                "Geração parada.",
                                onDismiss = onDismiss,
                                onRetry = onRetry,
                                // “Interrompido” já é o anúncio live desta fase.
                                announce = false,
                            )
                        }
                        TurnPhase.ERROR -> Column {
                            if (partial.isNotBlank()) {
                                StreamingMarkdown(partial, showCursor = false, throttleMs = streamThrottleFor(phase), leadingMark = inlineMark)
                            }
                            ChatErrorRow(
                                turn.error ?: "Não consegui gerar a resposta agora. Tente novamente.",
                                onDismiss = onDismiss,
                                onRetry = onRetry,
                            )
                        }
                    }
                }
            }
        }
    }
}

/**
 * Fallback legado do streaming (quando não há `activeTurn`, ex.: fluxos que
 * não passam pelo send). Mantém o comportamento anterior sem duplicar o M1.
 */
@Composable
private fun LegacyStreamingItem(
    partial: String,
    reasoning: String,
    reasoningDone: Boolean,
    reasoningExpanded: Boolean,
    onToggleReasoning: () -> Unit,
) {
    val motion = motionMillis(TURN_CROSSFADE_MS, rememberMotionScale())
    Box {
        Surface(
            color = MaterialTheme.colorScheme.surface,
            shape = RoundedCornerShape(12.dp),
            modifier = Modifier
                .fillMaxWidth()
                .padding(vertical = 4.dp),
        ) {
            Column(
                Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 12.dp),
            ) {
                AnimatedVisibility(
                    visible = reasoning.isNotBlank(),
                    enter = fadeIn(tween(motion)) + expandVertically(tween(motion)),
                    exit = fadeOut(tween(motion)) + shrinkVertically(tween(motion)),
                ) {
                    ReasoningSection(
                        text = reasoning,
                        completed = reasoningDone,
                        expanded = reasoningExpanded,
                        onToggle = onToggleReasoning,
                        modifier = Modifier.padding(bottom = 8.dp),
                    )
                }
                if (partial.isNotBlank()) {
                    StreamingMarkdown(
                        partial,
                        showCursor = true,
                        leadingMark = assistantInlineMark(),
                    )
                }
            }
        }
    }
}

/** M1 — skeleton da carga inicial do fio da nota. */
@Composable
private fun ScopeSkeleton() {
    Column(
        Modifier.fillMaxWidth().padding(top = 8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        repeat(3) { index ->
            Box(
                Modifier
                    .fillMaxWidth(if (index == 2) 0.6f else 1f)
                    .height(14.dp)
                    .clip(RoundedCornerShape(7.dp))
                    .background(MaterialTheme.colorScheme.surfaceVariant),
            )
        }
    }
}

/**
 * Card-first fase 1 — ações do card abaixo do preview do
 * `<texto-do-card>`. O alvo/estado vêm do payload capturado na geração.
 */
@Composable
private fun CardFirstActions(
    item: CopilotViewModel.ChatItem,
    card: CardPayload,
    vm: CopilotViewModel,
    destinations: List<InsertDestination>,
) {
    var showReplace by remember(item.id) { mutableStateOf(false) }
    var showTargets by remember(item.id) { mutableStateOf(false) }
    var showMenu by remember(item.id) { mutableStateOf(false) }
    var showEdit by remember(item.id) { mutableStateOf(false) }
    var editText by remember(item.id) { mutableStateOf("") }
    val verifications by vm.cardVerifications.collectAsState()
    val verifying by vm.cardVerifying.collectAsState()
    val notices by vm.cardVerificationNotices.collectAsState()
    val motion = motionMillis(CARD_MOTION_MS, rememberMotionScale())
    val copy = rememberCopyToClipboard()
    val haptic = LocalHapticFeedback.current
    val cardText = remember(item.text) { extractCardText(item.text).orEmpty() }
    val verification = verifications[item.id]
    val status = card.status
    val canInsert = canInsertCard(status)
    val canReplace = canReplaceCard(status, hashMatches = true)
    val replaceSuggested = canReplace && card.suggestedAction == CardSuggestedAction.REPLACE
    val canEdit = status != CardStatus.APPLIED &&
        status != CardStatus.DISMISSED &&
        status != CardStatus.FAILED
    Column(Modifier.fillMaxWidth().padding(top = 8.dp)) {
        Text(
            cardStatusLabel(status),
            style = MaterialTheme.typography.labelMedium,
            color = if (status == CardStatus.STALE || status == CardStatus.FAILED) {
                MaterialTheme.colorScheme.error
            } else {
                MaterialTheme.colorScheme.secondary
            },
        )
        card.targetLabel?.takeIf { it.isNotBlank() }?.let { target ->
            Text(
                "Destino: $target",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
        if (replaceSuggested && status == CardStatus.AVAILABLE) {
            Text(
                "Sugestão: substituir o texto atual (com confirmação).",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.secondary,
            )
        }
        if (card.capturedFrom == CardCapturedFrom.USER_PICK) {
            Text(
                "Esta sugestão foi gerada sem o contexto deste tópico. " +
                    "Revise antes de inserir.",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (status == CardStatus.STALE) {
            Text(
                "O texto mudou desde a geração. Você pode adicionar ao final, " +
                    "sem substituir.",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.error,
            )
        }
        if (status == CardStatus.TARGET_MISSING) {
            Text(
                "O destino não existe mais. Copie o texto ou dispense a sugestão.",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (status == CardStatus.APPLIED && !item.cardCanUndo) {
            Text(
                "Sessão encerrada: não é possível desfazer esta inserção.",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(2.dp),
                modifier = Modifier.weight(1f),
            ) {
                if (replaceSuggested) {
                    TextButton(onClick = { showReplace = true }) { Text("Substituir") }
                }
                if (canInsert) {
                    TextButton(onClick = {
                        haptic.performHapticFeedback(HapticFeedbackType.KeyboardTap)
                        vm.appendCard(item.id)
                    }) {
                        Text(if (item.cardTargetEmpty) "Usar este texto" else "Adicionar ao final")
                    }
                }
                if (canReplace && !replaceSuggested) {
                    TextButton(onClick = { showReplace = true }) { Text("Substituir") }
                }
                if (status == CardStatus.NO_TARGET) {
                    TextButton(onClick = { showTargets = true }) { Text("Escolher destino") }
                }
                if (status == CardStatus.FAILED) {
                    TextButton(onClick = { vm.retryCard(item.id) }) { Text("Tentar novamente") }
                }
            }
            Box {
                IconButton(
                    onClick = { showMenu = true },
                    modifier = Modifier.size(48.dp),
                ) {
                    Icon(
                        Icons.Default.MoreVert,
                        "Mais ações do card",
                        modifier = Modifier.size(18.dp),
                    )
                }
                DropdownMenu(
                    expanded = showMenu,
                    onDismissRequest = { showMenu = false },
                ) {
                    DropdownMenuItem(
                        text = { Text("Editar texto") },
                        enabled = canEdit,
                        onClick = {
                            showMenu = false
                            editText = cardText
                            showEdit = true
                        },
                    )
                    DropdownMenuItem(
                        text = {
                            Text(if (item.id in verifying) "Verificando..." else "Verificar")
                        },
                        enabled = item.id !in verifying && cardText.isNotBlank(),
                        onClick = {
                            showMenu = false
                            vm.verifyCard(item.id)
                        },
                    )
                    DropdownMenuItem(
                        text = { Text("Copiar") },
                        enabled = cardText.isNotBlank(),
                        onClick = {
                            showMenu = false
                            copy(vm.eligibleCardCopyText(item.id, cardText))
                        },
                    )
                    if (status == CardStatus.APPLIED) {
                        DropdownMenuItem(
                            text = {
                                Text(
                                    if (item.cardCanUndo) "Desfazer"
                                    else "Desfazer (sessão encerrada)",
                                )
                            },
                            enabled = item.cardCanUndo,
                            onClick = {
                                showMenu = false
                                vm.undoCard(item.id)
                            },
                        )
                    }
                    if (status != CardStatus.APPLIED && status != CardStatus.DISMISSED) {
                        DropdownMenuItem(
                            text = { Text("Dispensar") },
                            onClick = {
                                showMenu = false
                                vm.dismissCard(item.id)
                            },
                        )
                    }
                }
            }
        }
        // M2a: avisos/verificação entram e saem abaixo do card, sem reflow
        // seco. Guarda o último valor para o exit não ficar em branco.
        val notice = notices[item.id]
        var lastNotice by remember { mutableStateOf<String?>(null) }
        LaunchedEffect(notice) { if (notice != null) lastNotice = notice }
        AnimatedVisibility(
            visible = notice != null,
            enter = fadeIn(tween(motion)) + expandVertically(tween(motion)),
            exit = fadeOut(tween(motion)) + shrinkVertically(tween(motion)),
        ) {
            lastNotice?.let { text ->
                Text(
                    text,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.error,
                )
            }
        }
        var lastVerification by remember {
            mutableStateOf<com.bettertalker.app.data.verify.TextVerification?>(null)
        }
        LaunchedEffect(verification) { if (verification != null) lastVerification = verification }
        AnimatedVisibility(
            visible = verification != null,
            enter = fadeIn(tween(motion)) + expandVertically(tween(motion)),
            exit = fadeOut(tween(motion)) + shrinkVertically(tween(motion)),
        ) {
            lastVerification?.let { v ->
                Column {
                    Text(
                        "Verificação: ✓ ${v.summary.supported} · ⚠ ${v.summary.partial} · " +
                            "? ${v.summary.insufficient} · 💡 ${v.summary.creative}" +
                            if (v.limited) " (avaliação local)" else "",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    v.claims
                        .filter { it.status != com.bettertalker.app.data.verify.SupportStatus.SUPPORTED }
                        .take(3)
                        .forEach { claim ->
                            Text(
                                "⚠ “${claim.claim.text.take(80)}” — ${claim.reason}",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                }
            }
        }
    }
    if (showReplace) {
        AlertDialog(
            onDismissRequest = { showReplace = false },
            title = { Text("Substituir o texto?") },
            text = {
                Text(
                    "O conteúdo atual de “${card.targetLabel ?: "destino"}” será " +
                        "substituído pelo texto do card.",
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.KeyboardTap)
                    showReplace = false
                    vm.replaceCard(item.id)
                }) { Text("Substituir") }
            },
            dismissButton = {
                TextButton(onClick = { showReplace = false }) { Text("Cancelar") }
            },
        )
    }
    if (showTargets) {
        AlertDialog(
            onDismissRequest = { showTargets = false },
            title = { Text("Escolher destino") },
            text = {
                Column {
                    val choices = destinations.filter { it.sectionId != null }.take(8)
                    if (choices.isEmpty()) {
                        Text(
                            "Nenhum tópico disponível nesta nota. " +
                                "Gere novamente com o tópico em foco.",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    } else {
                        choices.forEach { dest ->
                            TextButton(onClick = {
                                showTargets = false
                                vm.pickCardTarget(item.id, dest.sectionId!!)
                            }) { Text(dest.label) }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { showTargets = false }) { Text("Cancelar") }
            },
        )
    }
    if (showEdit) {
        AlertDialog(
            onDismissRequest = { showEdit = false },
            title = { Text("Revisar texto do card") },
            text = {
                OutlinedTextField(
                    value = editText,
                    onValueChange = { editText = it },
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(max = 320.dp),
                    minLines = 6,
                    maxLines = 14,
                )
            },
            confirmButton = {
                TextButton(
                    enabled = editText.isNotBlank(),
                    onClick = {
                        showEdit = false
                        vm.updateCardText(item.id, editText)
                    },
                ) { Text("Salvar") }
            },
            dismissButton = {
                TextButton(onClick = { showEdit = false }) { Text("Cancelar") }
            },
        )
    }
}

/** #22-fix (P1): selo "BT · " inline — substitui a coluna de avatar (24dp). */
@Composable
private fun assistantInlineMark(): AnnotatedString {
    val color = MaterialTheme.colorScheme.onSurfaceVariant
    return remember(color) {
        buildAnnotatedString {
            withStyle(
                SpanStyle(
                    color = color,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 12.sp,
                )
            ) { append("BT · ") }
        }
    }
}

/**
 * T2 (Bug #13): ações de uma resposta do Copilot em composable/item PRÓPRIO
 * (fora do bubble) — resposta longa não consegue mais escondê-las no fim do
 * item; o auto-scroll mira este item (último da lista).
 */
@Composable
private fun MessageActions(
    item: CopilotViewModel.ChatItem,
    vm: CopilotViewModel,
    hasScope: Boolean,
    ttsReady: Boolean = false,
    speaking: Boolean = false,
    onSpeak: () -> Unit = {},
    onStopSpeak: () -> Unit = {},
    onClearConversation: () -> Unit = {},
    modifier: Modifier = Modifier
) {
    // #26-fix-c (UI): linha de ações rápidas ABAIXO da resposta (estilo
    // DeepSeek) — Copiar/Regenerar/Ouvir em 1 toque; avançadas no ⋯.
    val haptic = LocalHapticFeedback.current
    val copy = rememberCopyToClipboard()
    var menuOpen by remember { mutableStateOf(false) }
    Row(
        modifier = modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.Start,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        QuickAction(Icons.Default.ContentCopy, "Copiar texto") {
            copy(vm.eligibleCopyText(item.id, item.text, item.fromMe))
        }
        QuickAction(Icons.Default.Refresh, "Regenerar resposta") {
            vm.regenerateLastResponse()
        }
        QuickAction(
            icon = if (speaking) Icons.Default.Stop else Icons.AutoMirrored.Filled.VolumeUp,
            desc = speakButtonDescription(speaking, ttsReady),
            enabled = ttsReady,
        ) { if (speaking) onStopSpeak() else onSpeak() }
        // Ações avançadas continuam num overflow discreto da própria linha.
        Box {
            QuickAction(Icons.Default.MoreVert, "Mais ações") { menuOpen = true }
            DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                // Fase 18 §21: sugestão conversacional vira proposta F5.
                DropdownMenuItem(
                    text = { Text("Criar proposta") },
                    onClick = {
                        haptic.performHapticFeedback(HapticFeedbackType.KeyboardTap)
                        menuOpen = false
                        vm.createProposal(item.id)
                    }
                )
                // F2.3: manda a resposta para o tópico em foco (roteamento
                // pelo alvo atual; sem foco, cai no comportamento legado).
                if (hasScope) {
                    DropdownMenuItem(
                        text = { Text("Inserir no tópico") },
                        onClick = {
                            haptic.performHapticFeedback(HapticFeedbackType.KeyboardTap)
                            menuOpen = false
                            vm.insertEligibleTextIntoScope(item.id, item.text)
                        }
                    )
                }
                // T6 (Fase 2.1): "Limpar conversa" veio do sheet Ferramentas
                // (com diálogo de confirmação do ChatScreen).
                DropdownMenuItem(
                    text = {
                        Text("Limpar conversa", color = MaterialTheme.colorScheme.error)
                    },
                    onClick = {
                        haptic.performHapticFeedback(HapticFeedbackType.KeyboardTap)
                        menuOpen = false
                        onClearConversation()
                    }
                )
            }
        }
    }
}

/**
 * #ui-polish: copiar para o clipboard no caminho moderno (suspend) —
 * `LocalClipboard` + `ClipEntry` (o `LocalClipboardManager` está deprecado).
 */
@Composable
private fun rememberCopyToClipboard(): (String) -> Unit {
    val clipboard = androidx.compose.ui.platform.LocalClipboard.current
    val scope = rememberCoroutineScope()
    return { text ->
        scope.launch {
            clipboard.setClipEntry(
                androidx.compose.ui.platform.ClipEntry(
                    android.content.ClipData.newPlainText("texto", text)
                )
            )
        }
    }
}

/** #26-fix-c (UI): botão de ação rápida — alvo 32dp, ícone 16dp, cinza. */
@Composable
private fun QuickAction(
    icon: ImageVector,
    desc: String,
    enabled: Boolean = true,
    onClick: () -> Unit,
) {
    val haptic = LocalHapticFeedback.current
    IconButton(
        onClick = {
            haptic.performHapticFeedback(HapticFeedbackType.KeyboardTap)
            onClick()
        },
        enabled = enabled,
        modifier = Modifier.size(48.dp),
    ) {
        Icon(
            icon, desc,
            modifier = Modifier.size(16.dp),
            tint = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

/**
 * #26-fix-c (DeepSeek Web): ações da PERGUNTA do usuário — diretas na bolha
 * (sem ⋮): "Editar pergunta" preenche o composer; o próximo envio substitui
 * a antiga; "Copiar pergunta" copia o texto.
 */
@Composable
private fun UserMessageActions(
    item: CopilotViewModel.ChatItem,
    onEdit: (CopilotViewModel.ChatItem) -> Unit,
) {
    val copy = rememberCopyToClipboard()
    Row(verticalAlignment = Alignment.CenterVertically) {
        QuickAction(Icons.Default.Edit, "Editar pergunta") { onEdit(item) }
        QuickAction(Icons.Default.ContentCopy, "Copiar pergunta") {
            copy(item.text)
        }
    }
}

/** T4 (voz): rótulo do botão de leitura. Puro/testável. */
internal fun speakButtonLabel(speaking: Boolean): String =
    if (speaking) "⏸ Parar" else "▶ Ouvir"

/** T4 (voz): descrição acessível do botão de leitura. Puro/testável. */
internal fun speakButtonDescription(speaking: Boolean, ready: Boolean): String = when {
    !ready -> "Leitura em voz alta indisponível"
    speaking -> "Parar leitura"
    else -> "Ouvir a resposta em voz alta"
}

/** T2 (Bug #13): kinds sem ações (têm corpo próprio); só texto do Copilot tem. */
private val ACTIONLESS_KINDS = setOf("ideas", "refs", "bases", "sections", "draft")

/**
 * T1 (chat minimalista): quick actions do olá só antes da 1ª mensagem do
 * usuário e com o composer vazio. Puro/testável (sem Compose).
 */
internal fun shouldShowSuggestions(hasUserMessage: Boolean, inputBlank: Boolean): Boolean =
    !hasUserMessage && inputBlank

/**
 * #25-fix-a: índice do último ITEM DE MENSAGEM — alvo do auto-scroll quando
 * chega mensagem nova. Cards (fontes/proposta/estrutura) e estados renderizam
 * DEPOIS das mensagens e NÃO entram aqui (antes, o alvo era o último item e o
 * card escondia a resposta). Puro/testável.
 */
internal fun lastMessageIndex(
    messageCount: Int,
    hasContext: Boolean,
    hasTopicEmpty: Boolean,
): Int {
    val offset = (if (hasContext) 1 else 0) + (if (hasTopicEmpty) 1 else 0)
    return (offset + messageCount - 1).coerceAtLeast(0)
}

/**
 * M2a — âncora do turno ativo: índice do item `turn-<turnId>` (começo dele).
 * Com turno visível, fica DEPOIS das mensagens e dos itens auxiliares
 * (proveniência/propostas); sem turno, cai na última mensagem.
 *
 * [itemsBeforeTurn] é a contagem determinística dos itens renderizados entre
 * as mensagens e o turno (não um booleano): pode haver proveniência e mais de
 * uma proposta ao mesmo tempo. [hasThreadEmpty] deve refletir o item real
 * `thread-empty` (messages.isEmpty()), não a condição de escopo.
 * Puro/testável.
 */
internal fun turnAnchorIndex(
    messageCount: Int,
    hasContext: Boolean,
    hasThreadEmpty: Boolean,
    activeTurnVisible: Boolean,
    itemsBeforeTurn: Int = 0,
): Int {
    val offset = (if (hasContext) 1 else 0) + (if (hasThreadEmpty) 1 else 0)
    return if (activeTurnVisible) {
        offset + messageCount + itemsBeforeTurn.coerceAtLeast(0)
    } else {
        lastMessageIndex(messageCount, hasContext, hasThreadEmpty)
    }
}

/** Itens de proveniência: 1 quando há evidence OU focusSources. */
internal fun provenanceItemCount(evidenceCount: Int, hasFocusSources: Boolean): Int =
    if (evidenceCount > 0 || hasFocusSources) 1 else 0

/** Itens de proposta efetivamente renderizados (podem coexistir). */
internal fun proposalItemCount(vararg present: Boolean): Int = present.count { it }

/** #25-fix-a: ação do efeito de mensagem nova. Puro/testável. */
internal sealed interface MessagesEffect {
    /**
     * Rola até [index]. [instant] = primeiro carregamento (sem animar pelo
     * histórico); false = mensagem nova acompanhando o fim.
     */
    data class ScrollTo(val index: Int, val instant: Boolean = false) : MessagesEffect
    data object CountUnseen : MessagesEffect
    data object Nothing : MessagesEffect
}

/**
 * #25-fix-a / #26-fix — ação do efeito de CONTEÚDO NOVO (mensagem e/ou
 * proposta). Uma decisão por evento: mensagem+proposta juntas contam 1×.
 * Com `followEnd` E já no fim (`atBottom`): mensagem → última MENSAGEM;
 * proposta no fim → último ITEM (o card renderiza DEPOIS das mensagens).
 * Sem seguir o fim (ou fora dele): conta uma nova.
 *
 * `initialLoad`: primeira carga não vazia → posiciona no fim de forma
 * instantânea (`instant = true`), sem atravessar o histórico.
 * Nada novo (remoções) → Nothing. Puro/testável.
 */
internal fun messagesEffect(
    messageAdded: Boolean,
    proposalAdded: Boolean,
    messageCount: Int,
    hasContext: Boolean,
    hasTopicEmpty: Boolean,
    lastItemIndex: Int,
    followEnd: Boolean,
    initialLoad: Boolean = false,
    atBottom: Boolean = followEnd,
): MessagesEffect = when {
    initialLoad -> MessagesEffect.ScrollTo(lastItemIndex, instant = true)
    !messageAdded && !proposalAdded -> MessagesEffect.Nothing
    followEnd && atBottom -> MessagesEffect.ScrollTo(
        if (proposalAdded) lastItemIndex
        else lastMessageIndex(messageCount, hasContext, hasTopicEmpty),
        instant = false,
    )
    else -> MessagesEffect.CountUnseen
}

/** T2 (Bug #13): resposta do Copilot de texto corrido → tem item de ações. */
internal fun hasMessageActions(item: CopilotViewModel.ChatItem): Boolean =
    !item.fromMe && item.kind !in ACTIONLESS_KINDS

/**
 * T2 (Bug #13): itens do estado de execução no fim da lista (espelha o
 * `when (runState)` do LazyColumn). #26-fix-c (UI): o indicador "Pensando…"
 * e o texto parcial ocupam o MESMO slot (um substitui o outro) — o estado
 * de execução vale sempre 1 item. Puro/testável.
 */
internal fun runStateItemCount(runState: ChatRunState): Int =
    when (runState) {
        is ChatRunState.Sending, is ChatRunState.Generating,
        is ChatRunState.Error, is ChatRunState.Cancelled -> 1
        else -> 0
    }

/**
 * T2 (Bug #13): índice do último item do LazyColumn — alvo do auto-scroll ao
 * fim. Espelha a ordem real dos itens (contexto, mensagens — já com as ações
 * dentro —, fontes, proposta, estados). Puro/testável.
 */
internal fun chatLastItemIndex(
    messageCount: Int,
    hasContext: Boolean,
    hasTopicEmpty: Boolean,
    hasProvenance: Boolean,
    hasProposal: Boolean,
    runStateItems: Int
): Int {
    val total = (if (hasContext) 1 else 0) +
        (if (hasTopicEmpty) 1 else 0) +
        messageCount +
        (if (hasProvenance) 1 else 0) +
        (if (hasProposal) 1 else 0) +
        runStateItems
    return (total - 1).coerceAtLeast(0)
}

/**
 * UX-2.3 — o handoff do turno (streaming → mensagem persistida no Room) é
 * identificado pela identidade real do turno: a última mensagem persistida é a
 * resposta do turno ativo (`turnId` igual e `fromMe == false`). Nesse caso, não
 * é novidade nem exige scroll extra.
 */
internal fun isTurnHandoff(
    activeTurn: TurnUiState?,
    messages: List<CopilotViewModel.ChatItem>,
): Boolean = activeTurn != null && messages.any { m ->
    !m.fromMe && m.turnId.isNotBlank() && m.turnId == activeTurn.turnId
}

internal fun isTurnHandoff(
    activeTurnId: String?,
    lastMessageTurnId: String?,
    lastMessageFromMe: Boolean,
): Boolean = !activeTurnId.isNullOrBlank() &&
    !lastMessageFromMe &&
    lastMessageTurnId == activeTurnId

/**
 * UX-2.3 — a mensagem persistida do turno ativo pode estar oculta enquanto o
 * turno ainda está visível (Room antes de DONE). A contagem de itens
 * renderizados precisa excluir essa mensagem para manter os índices da
 * LazyColumn coerentes.
 */
internal fun hasHiddenTurnMessage(
    showActiveTurn: Boolean,
    activeTurn: TurnUiState?,
    messages: List<CopilotViewModel.ChatItem>,
): Boolean = showActiveTurn && activeTurn != null &&
    messages.any { m -> !m.fromMe && m.turnId.isNotBlank() && m.turnId == activeTurn.turnId }

internal fun isTurnHandoffArrival(
    presence: Boolean,
    alreadyHandled: Boolean,
): Boolean = presence && !alreadyHandled

internal fun handoffArrival(
    presence: Boolean,
    alreadyHandled: Boolean,
): Boolean = isTurnHandoffArrival(presence, alreadyHandled)

internal fun renderedMessageCount(
    messageCount: Int,
    hiddenTurnMessage: Boolean,
): Int = if (hiddenTurnMessage) (messageCount - 1).coerceAtLeast(0) else messageCount

internal fun visibleMessageCount(
    messageCount: Int,
    hiddenTurnMessage: Boolean,
): Int = renderedMessageCount(messageCount, hiddenTurnMessage)

/** UX-2.3 — Room já contém (ou não) a mensagem final do turno. */
internal fun isRoomHandoff(activeTurn: TurnUiState?, finalInMessages: Boolean): Boolean =
    activeTurn != null && activeTurn.finalMessageId != null && finalInMessages

internal fun turnHandoffReady(activeTurn: TurnUiState?, finalInMessages: Boolean): Boolean =
    isRoomHandoff(activeTurn, finalInMessages)

/** T3 — texto exibido após remover as tags de criação + flag do badge. */
data class SuggestionText(val text: String, val hasSuggestion: Boolean)

private val SUGGESTION_PAIR = Regex(
    Regex.escape(com.bettertalker.app.data.llm.SUGGESTION_OPEN) + "(.*?)" +
        Regex.escape(com.bettertalker.app.data.llm.SUGGESTION_CLOSE),
    RegexOption.DOT_MATCHES_ALL,
)

/**
 * T3 — remove as tags `〈sugestão〉…〈/sugestão〉` do texto exibido (elas são
 * invisíveis ao usuário, que vê o badge 💡 Sugestão criativa) e sinaliza a
 * presença de criação. Tags soltas (sem par) também somem. Puro/testável.
 */
fun stripSuggestionTags(md: String): SuggestionText {
    if (md.isBlank()) return SuggestionText(md, false)
    val has = md.contains(com.bettertalker.app.data.llm.SUGGESTION_OPEN)
    val cleaned = SUGGESTION_PAIR.replace(md) { it.groupValues[1] }
        .replace(com.bettertalker.app.data.llm.SUGGESTION_OPEN, "")
        .replace(com.bettertalker.app.data.llm.SUGGESTION_CLOSE, "")
    return SuggestionText(cleaned, has)
}

/**
 * #15b — pipeline de render da bolha do assistente: primeiro o badge de
 * sugestão ([stripSuggestionTags] detecta `〈sugestão〉`), depois a remoção
 * das demais tags internas (`〈decisão〉`, órfãs) via stripPromptTags — o
 * badge continua (o par `〈sugestão〉` já saiu na 1ª etapa). Puro/testável.
 */
internal fun cleanedForRender(md: String): SuggestionText {
    val suggested = stripSuggestionTags(md)
    return suggested.copy(
        // exp/chat-contrast (2026-10-22): material colado do S-34 chega com
        // HTML inline (<b>, <span style="color:…">) e o chat é markdown-only —
        // antes a tag aparecia CRUA na conversa. Converte para markdown/texto
        // (e a cor inline some: o chat não tem paleta de destaque).
        text = com.bettertalker.app.data.util.HtmlInlineSanitizer.htmlInlineToMarkdown(
            stripIncompleteInternalTagSuffix(
                com.bettertalker.app.data.util.stripPromptTags(suggested.text)
            )
        )
    )
}

/**
 * #21-fix: strip por bloco — o parse roda no texto cru (a tag
 * `<texto-do-card>` já virou bloco próprio) e cada bloco perde os marcadores
 * internos; o conteúdo do card fica preservado (só os marcadores saem).
 * Puro/testável.
 */
internal fun cleanBlocks(blocks: List<MdBlock>): List<MdBlock> = blocks.map { b ->
    when (b) {
        is MdBlock.Title -> b.copy(text = cleanedForRender(b.text).text)
        is MdBlock.Quote -> b.copy(text = cleanedForRender(b.text).text)
        is MdBlock.Bullet -> b.copy(text = cleanedForRender(b.text).text)
        is MdBlock.Check -> b.copy(text = cleanedForRender(b.text).text)
        is MdBlock.Para -> b.copy(text = cleanedForRender(b.text).text)
        is MdBlock.TextForCard -> b.copy(
            text = com.bettertalker.app.data.util.HtmlInlineSanitizer.htmlInlineToMarkdown(
                stripInternalTags(b.text)
            )
        )
        is MdBlock.Divider -> b
    }
}

private data class BlockReferenceLinks(
    val bibleLinks: List<InlineBibleLink> = emptyList(),
    val publicationLinks: List<PublicationDisplayLink> = emptyList(),
)

private fun MdBlock.referenceText(): String? = when (this) {
    is MdBlock.Title -> text
    is MdBlock.Quote -> text
    is MdBlock.Bullet -> text
    is MdBlock.Check -> text
    is MdBlock.Para -> text
    else -> null
}

/** Texto formatado do assistente (markdown próprio, selecionável). */
@Composable
fun ChatMessageText(
    md: String,
    modifier: Modifier = Modifier,
    onUseInCard: ((String) -> Unit)? = null,
    /** #22-fix (P1): selo prependado ao primeiro bloco de texto (ex.: "BT · "). */
    leadingMark: AnnotatedString? = null,
    /** UX-REF-1A2: referências bíblicas detectadas viram links. */
    onOpenBibleReference: ((BibleReferenceOccurrence) -> Unit)? = null,
    /** UX-REF-1B.3-B1: referências de publicação detectadas viram links. */
    onOpenPublicationReference: ((PublicationDisplayLink) -> Unit)? = null,
    /** UX-REF-1D: alvo exato com âncora para o host abrir o leitor local. */
    onOpenReference: ((ReferenceTarget) -> Unit)? = null,
    /** Card-first: ações renderizadas dentro do disclosure `<texto-do-card>`. */
    cardActions: (@Composable () -> Unit)? = null,
) {
    if (md.isBlank()) return
    // #21-fix: parse ANTES do strip — o <texto-do-card> vira bloco próprio
    // (posição preservada) e o strip de marcadores roda por bloco.
    val hasSuggestion = remember(md) { stripSuggestionTags(md).hasSuggestion }
    val blocks = remember(md) { cleanBlocks(parseBlocks(md)) }
    val systemUriHandler = LocalUriHandler.current
    val referenceLinks = remember(blocks) {
        blocks.mapIndexed { blockIndex, block ->
            val text = block.referenceText().orEmpty()
            if (text.isBlank()) {
                BlockReferenceLinks()
            } else {
                BlockReferenceLinks(
                    bibleLinks = bibleDisplayLinks(
                        sourceText = text,
                        occurrences = BibleReferenceSpanDetector.detect(text),
                        blockIndex = blockIndex,
                    ),
                    publicationLinks = publicationDisplayLinks(
                        sourceText = text,
                        occurrences = PublicationReferenceSpanDetector.detect(text),
                        blockIndex = blockIndex,
                    ),
                )
            }
        }
    }
    val publicationLinksById = remember(referenceLinks) {
        referenceLinks.flatMap { it.publicationLinks }.associateBy { it.id }
    }
    val targetsById = remember(referenceLinks) {
        referenceLinks.flatMap { links ->
            links.bibleLinks.map { it.id to it.toReferenceTarget() } +
                links.publicationLinks.map { it.id to it.toReferenceTarget() }
        }.toMap()
    }
    val hasBibleLinks = referenceLinks.any { it.bibleLinks.isNotEmpty() } &&
        (onOpenReference != null || onOpenBibleReference != null)
    val hasPublicationLinks = publicationLinksById.isNotEmpty() &&
        (onOpenReference != null || onOpenPublicationReference != null)
    val hasLinks = hasBibleLinks || hasPublicationLinks
    val combinedUriHandler = remember(
        systemUriHandler,
        onOpenReference,
        onOpenBibleReference,
        onOpenPublicationReference,
        targetsById,
        publicationLinksById,
    ) {
        object : UriHandler {
            override fun openUri(uri: String) {
                val isReferenceScheme = uri.startsWith(BIBLE_LINK_URI_PREFIX) ||
                    uri.startsWith(PUBLICATION_LINK_URI_PREFIX)
                if (!isReferenceScheme) {
                    systemUriHandler.openUri(uri)
                    return
                }
                val id = referenceIdFromUri(uri) ?: return
                val target = referenceTargetFromUri(uri, targetsById) ?: return
                if (onOpenReference != null) {
                    onOpenReference(target)
                    return
                }
                when (target) {
                    is ReferenceTarget.Bible ->
                        onOpenBibleReference?.invoke(target.occurrence)
                    is ReferenceTarget.Publication -> {
                        val link = publicationLinksById[id]
                        if (link != null) onOpenPublicationReference?.invoke(link)
                    }
                }
            }
        }
    }
    val body: @Composable () -> Unit = {
        Column(modifier, verticalArrangement = Arrangement.spacedBy(14.dp)) {
            if (hasSuggestion) {
                Text(
                    "💡 Sugestão criativa",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.secondary
                )
            }
            var markPending = leadingMark
            var actionsPlaced = false
            blocks.forEachIndexed { blockIndex, block ->
                // #22-fix (P1): o selo entra no PRIMEIRO bloco de texto
                // (Divider/TextForCard não consomem).
                val isTextBlock = block is MdBlock.Title || block is MdBlock.Quote ||
                    block is MdBlock.Bullet || block is MdBlock.Check || block is MdBlock.Para
                val mark = if (isTextBlock) markPending else null
                if (isTextBlock) markPending = null
                // Card-first: um card por resposta. Se o modelo devolver um
                // segundo bloco, ele vira texto normal com aviso — nunca uma
                // segunda ação de insert.
                if (block is MdBlock.TextForCard && cardActions != null && actionsPlaced) {
                    Text(
                        "Um card por resposta — este trecho extra não foi incluído.",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.error,
                    )
                    cardInnerBlocks(block.text).forEach { inner ->
                        RenderBlock(inner, mark = null, onUseInCard = null)
                    }
                    return@forEachIndexed
                }
                // #20-fix-a/3.4: o card é um disclosure; as ações só existem
                // dentro dele e nunca aparecem antes do "Ver".
                val links = referenceLinks[blockIndex]
                RenderBlock(
                    block = block,
                    mark = mark,
                    onUseInCard = onUseInCard,
                    cardActions = if (block is MdBlock.TextForCard && !actionsPlaced) {
                        actionsPlaced = true
                        cardActions
                    } else {
                        null
                    },
                    bibleLinks = if (onOpenReference != null || onOpenBibleReference != null) {
                        links.bibleLinks
                    } else {
                        emptyList()
                    },
                    publicationLinks = if (
                        onOpenReference != null || onOpenPublicationReference != null
                    ) {
                        links.publicationLinks
                    } else {
                        emptyList()
                    },
                )
            }
        }
    }
    SelectionContainer {
        if (hasLinks) {
            CompositionLocalProvider(LocalUriHandler provides combinedUriHandler) { body() }
        } else {
            body()
        }
    }
}

/**
 * #20-fix-a: render de um bloco markdown — extraído do ChatMessageText para
 * ser reusado dentro do `<texto-do-card>` (preview formatado) e no
 * ProposalCard (#26-fix, mesmo visual).
 */
@Composable
internal fun RenderBlock(
    block: MdBlock,
    mark: AnnotatedString?,
    onUseInCard: ((String) -> Unit)?,
    cardActions: (@Composable () -> Unit)? = null,
    bibleLinks: List<InlineBibleLink> = emptyList(),
    publicationLinks: List<PublicationDisplayLink> = emptyList(),
) {
    when (block) {
        is MdBlock.Title -> Text(
            markInline(block.text, mark, bibleLinks, publicationLinks),
            // P1: pesos e lineHeights vêm da AppTypography.
            style = if (block.level >= 3) MaterialTheme.typography.titleMedium
            else MaterialTheme.typography.titleLarge,
            modifier = Modifier
                .padding(top = 4.dp)
                .semantics { heading() },
        )
        is MdBlock.Quote -> RenderQuote(block.text, mark, bibleLinks, publicationLinks)
        is MdBlock.Divider -> HorizontalDivider(
            modifier = Modifier.padding(vertical = 2.dp),
            thickness = 1.dp,
            color = MaterialTheme.colorScheme.outline.copy(alpha = 0.6f)
        )
        is MdBlock.Bullet -> RenderBullet(block, mark, bibleLinks, publicationLinks)
        is MdBlock.Check -> RenderCheck(block, mark, bibleLinks, publicationLinks)
        is MdBlock.Para -> Text(
            markInline(block.text, mark, bibleLinks, publicationLinks),
            style = MaterialTheme.typography.bodyLarge
        )
        is MdBlock.TextForCard -> RenderTextForCard(
            block = block,
            onUseInCard = onUseInCard,
            cardActions = cardActions,
        )
    }
}

@Composable
private fun RenderQuote(
    text: String,
    mark: AnnotatedString?,
    bibleLinks: List<InlineBibleLink> = emptyList(),
    publicationLinks: List<PublicationDisplayLink> = emptyList(),
) {
    Row(
        Modifier
            .fillMaxWidth()
            .height(IntrinsicSize.Min)
            .padding(vertical = 6.dp)
    ) {
        Box(
            Modifier
                .width(4.dp)
                .fillMaxHeight()
                .background(
                    // exp/chat-contrast (2026-10-22): barra da citação com
                    // primary dava 1,55:1 no light — o tertiary passa 3:1.
                    MaterialTheme.colorScheme.tertiary,
                    MaterialTheme.shapes.small
                )
        )
        Spacer(Modifier.width(10.dp))
        Text(
            markInline(text, mark, bibleLinks, publicationLinks),
            style = MaterialTheme.typography.bodyLarge,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            fontStyle = androidx.compose.ui.text.font.FontStyle.Italic
        )
    }
}

@Composable
private fun RenderBullet(
    block: MdBlock.Bullet,
    mark: AnnotatedString?,
    bibleLinks: List<InlineBibleLink> = emptyList(),
    publicationLinks: List<PublicationDisplayLink> = emptyList(),
) {
    Row(
        verticalAlignment = Alignment.Top,
        // #22-fix-b: recuo progressivo por profundidade.
        modifier = Modifier.padding(start = (block.depth * 16).dp),
    ) {
        Text(
            // T2: lista ordenada preserva o número; #22-fix-b:
            // sub-nível usa ○ (como o web); topo segue "•".
            bulletMarker(block.number, block.depth),
            style = MaterialTheme.typography.bodyLarge,
            // #22-fix-b: o negrito é do primeiro nível.
            fontWeight = if (block.depth == 0) FontWeight.Bold else FontWeight.Normal,
            modifier = Modifier.widthIn(min = 26.dp)
        )
        Text(
            markInline(block.text, mark, bibleLinks, publicationLinks),
            style = MaterialTheme.typography.bodyLarge,
        )
    }
}

@Composable
private fun RenderCheck(
    block: MdBlock.Check,
    mark: AnnotatedString?,
    bibleLinks: List<InlineBibleLink> = emptyList(),
    publicationLinks: List<PublicationDisplayLink> = emptyList(),
) {
    Row(
        verticalAlignment = Alignment.Top,
        // #22-fix-b: recuo progressivo por profundidade.
        modifier = Modifier.padding(start = (block.depth * 16).dp),
    ) {
        Text(
            if (block.done) "☑  " else "☐  ",
            style = MaterialTheme.typography.bodyLarge,
            color = if (block.done) MaterialTheme.colorScheme.primary
            else MaterialTheme.colorScheme.secondary,
            modifier = Modifier.widthIn(min = 26.dp)
        )
        Text(
            markInline(block.text, mark, bibleLinks, publicationLinks),
            style = MaterialTheme.typography.bodyLarge,
        )
    }
}

/**
 * #20-fix-a: preview do `<texto-do-card>` — parseia markdown dentro do bloco
 * (títulos, listas, sub-listas com ○). O INSERT continua passando o texto
 * CRU (`onUseInCard(block.text)`) — o editor rich entende markdown.
 */
@Composable
private fun RenderTextForCard(
    block: MdBlock.TextForCard,
    onUseInCard: ((String) -> Unit)?,
    cardActions: (@Composable () -> Unit)? = null,
) {
    val innerBlocks = remember(block.text) { cardInnerBlocks(block.text) }
    val summary = remember(block.text) {
        val plain = cardTextToMarkdown(block.text)
        val words = plain.split(Regex("\\s+")).count { it.isNotBlank() }
        "${words.coerceAtLeast(1)} palavras · toque em Ver para revisar"
    }
    CardDisclosure(
        title = "Texto para o card",
        summary = summary,
        stateKey = block.text,
        // O texto do card é a própria resposta do Copilot: nasce aberto para
        // não desaparecer no handoff do streaming. O usuário ainda pode
        // recolher manualmente.
        initiallyExpanded = true,
    ) {
        Column(Modifier.fillMaxWidth()) {
            innerBlocks.forEach { inner ->
                RenderBlock(inner, mark = null, onUseInCard = null)
            }
        }
        if (onUseInCard != null) {
            TextButton(onClick = { onUseInCard(cardTextToMarkdown(block.text)) }) {
                Text("⤓ Usar no card")
            }
        }
        cardActions?.invoke()
    }
}

/**
 * #20-fix-a: blocos do preview do card — cards aninhados são ignorados
 * (nunca existem na prática). Cada bloco passa por `cardTextToMarkdown`
 * para o preview renderizar HTML (`<p><b>Papel:</b>…`) como markdown,
 * exatamente como o insert no editor. Puro/testável.
 */
internal fun cardInnerBlocks(text: String): List<MdBlock> =
    parseBlocks(text)
        .filter { it !is MdBlock.TextForCard }
        .map(::cardBlockToMarkdown)

private fun cardBlockToMarkdown(block: MdBlock): MdBlock = when (block) {
    is MdBlock.Title -> block.copy(text = cardTextToMarkdown(block.text))
    is MdBlock.Quote -> block.copy(text = cardTextToMarkdown(block.text))
    is MdBlock.Bullet -> block.copy(text = cardTextToMarkdown(block.text))
    is MdBlock.Check -> block.copy(text = cardTextToMarkdown(block.text))
    is MdBlock.Para -> block.copy(text = cardTextToMarkdown(block.text))
    else -> block
}

/**
 * #E2E-fix: o bloco `<texto-do-card>` pode vir em HTML
 * (`<p><b>Papel:</b> …</p>`), mas o insert no editor é MARKDOWN
 * (`insertMarkdown`) — HTML cru perdia o negrito dos papéis e o Ensaio não
 * reconhecia os turnos. Decodifica entidades e converte `<b>/<strong>` →
 * `**`, `<i>/<em>` → `*`, `<br>`/`<p>` em quebras. Puro/testável.
 */
internal fun cardTextToMarkdown(text: String): String {
    var s = decodeHtmlEntities(text)
    s = s.replace(Regex("(?i)<br\\s*/?>"), "\n")
    s = s.replace(Regex("(?i)</p>\\s*<p\\b[^>]*>"), "\n\n")
    s = s.replace(Regex("(?i)</?p\\b[^>]*>"), "\n\n")
    s = s.replace(Regex("(?i)</?(b|strong)>"), "**")
    s = s.replace(Regex("(?i)</?(i|em)>"), "*")
    s = s.replace(Regex("<[^>]+>"), "")
    return s.replace(Regex("[ \\t]+"), " ")
        .replace(Regex("\\n{3,}"), "\n\n")
        .trim()
}

/** #22-fix-b: marcador do item de lista (○ em sub-níveis; • no topo). Puro/testável. */
internal fun bulletMarker(number: Int?, depth: Int): String =
    number?.let { "$it.  " } ?: if (depth > 0) "○  " else "•  "

@Composable
private fun markInline(
    text: String,
    mark: AnnotatedString?,
    bibleLinks: List<InlineBibleLink> = emptyList(),
    publicationLinks: List<PublicationDisplayLink> = emptyList(),
): AnnotatedString = inline(
    text = text,
    bibleLinks = bibleLinks,
    publicationLinks = publicationLinks,
    leading = mark,
)

@Composable
private fun IdeasBody(
    item: CopilotViewModel.ChatItem,
    vm: CopilotViewModel,
    destinations: List<InsertDestination>
) {
    if (item.section.isNotBlank()) {
        Text(item.section, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(4.dp))
    }
    // sem "escondidos" locais: dispensar reescreve a mensagem no banco,
    // então o número exibido é sempre o número que "insere a N" usa
    item.cards.forEachIndexed { i, card ->
        IdeaCardRow(
            card = card,
            destinations = destinations,
            number = i + 1,
            onInsert = { body, dest -> vm.insert(card, body, dest) },
            onDismiss = { vm.dismissIdeaCard(item.id, i) }
        )
        if (i < item.cards.lastIndex) Spacer(Modifier.height(8.dp))
    }
}

@Composable
private fun SectionsBody(
    item: CopilotViewModel.ChatItem,
    vm: CopilotViewModel,
    sectionBusy: String?,
    liveSections: List<OutlineSection>
) {
    if (item.text.isNotBlank()) {
        Text(item.text, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(6.dp))
    }
    item.secItems.forEachIndexed { i, s ->
        // conteúdo atual da seção (subtópicos, refs): resolve pelo título
        val body = liveSections.firstOrNull { it.title == s.title }?.body.orEmpty()
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.padding(start = (s.level * 12).dp)
        ) {
            Column(Modifier.weight(1f)) {
                Text(
                    "${i + 1}. ${s.title}",
                    style = MaterialTheme.typography.titleSmall,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    softWrap = true,
                )
                if (s.minutes != null) {
                    Text(
                        "${s.minutes} min",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.secondary
                    )
                }
                if (body.isNotBlank()) {
                    Text(
                        body.take(140) + if (body.length > 140) "…" else "",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.secondary
                    )
                }
            }
            TextButton(
                onClick = { vm.generateForSectionTitle(s.title) },
                enabled = sectionBusy != s.title
            ) { Text(generateIdeasActionLabel(sectionBusy == s.title)) }
        }
        if (i < item.secItems.lastIndex) Spacer(Modifier.height(6.dp))
    }
}

@Composable
private fun DraftBody(
    item: CopilotViewModel.ChatItem,
    vm: CopilotViewModel,
    draft: List<DraftSection>,
    merges: List<com.bettertalker.app.data.util.PastedOutlineAnalyzer.MergeSuggestion>
) {
    if (item.draftTitle.isNotBlank()) {
        Text(item.draftTitle, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(2.dp))
    }
    Text(
        "Toque para editar, ou diga “tópico 2 chama X”, “10 min no 3”, “fundir 1 e 2”.",
        style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.secondary
    )
    Spacer(Modifier.height(6.dp))
    // índices operam no draft atual (mensagem única, sempre ressincronizada)
    item.draftItems.forEachIndexed { i, d ->
        DraftRow(
            index = i,
            title = d.title,
            minutes = d.minutes,
            included = d.included,
            body = d.body,
            level = d.level,
            onTitle = { vm.updateDraftTitle(i, it) },
            onMinutes = { vm.updateDraftMinutes(i, it) },
            onToggle = { vm.toggleDraftInclude(i) },
            onRemove = { vm.removeDraft(i) }
        )
        Spacer(Modifier.height(6.dp))
    }
    if (draft.isNotEmpty()) {
        merges.forEach { m ->
            val a = draft.getOrNull(m.a)?.title ?: return@forEach
            val b = draft.getOrNull(m.b)?.title ?: return@forEach
            Column(Modifier.padding(10.dp)) {
                Text("Parecem o mesmo tópico — fundir?", style = MaterialTheme.typography.titleSmall)
                Text("• $a", style = MaterialTheme.typography.bodySmall)
                Text("• $b", style = MaterialTheme.typography.bodySmall)
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { vm.acceptMerge(m.a, m.b) }) { Text("Fundir") }
                    TextButton(onClick = { vm.dismissMerge(m.a, m.b) }) { Text("Manter separados") }
                }
            }
            Spacer(Modifier.height(6.dp))
        }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(
            onClick = { vm.linkDraft() },
            enabled = item.draftItems.size >= 2
        ) { Text("Vincular") }
        Spacer(Modifier.weight(1f))
        OutlinedButton(onClick = { vm.clearDraft() }) { Text("Descartar") }
    }
}

@Composable
private fun RefsBody(
    vm: CopilotViewModel,
    dl: DownloadCtl,
    ctx: android.content.Context,
    scope: kotlinx.coroutines.CoroutineScope,
    title: String,
    detectedJson: String
) {
    var statuses by remember(detectedJson) { mutableStateOf<List<RefDetector.RefStatus>?>(null) }
    var tick by remember(detectedJson) { mutableStateOf(0) }
    LaunchedEffect(detectedJson, tick) {
        statuses = try {
            vm.resolveChatRefs(detectedJson)
        } catch (_: Exception) {
            emptyList()
        }
    }
    if (title.isNotBlank()) {
        Text(title, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(4.dp))
    }
    val cur = statuses
    if (cur == null) {
        Text("Verificando…", color = MaterialTheme.colorScheme.secondary)
    } else if (cur.isEmpty()) {
        Text("Nenhuma referência encontrada.")
    } else {
        // Uma publicação, N unidades: o grupo aparece uma vez e as unidades
        // abaixo (ex.: Ame as Pessoas — Apêndice A × Lição 9, ponto 5).
        cur.groupBy { refGroupKey(it.ref) }.forEach { (_, items) ->
            val grouped = items.size > 1
            if (grouped) {
                Text(
                    refGroupHeader(items.first().ref, items.size),
                    fontWeight = FontWeight.Bold,
                    style = MaterialTheme.typography.bodySmall
                )
            }
            items.forEach { st ->
                RefFullRow(
                    st, dl, ctx, scope,
                    showLabel = !grouped,
                    onDownloaded = { tick++ },
                )
            }
            Spacer(Modifier.height(4.dp))
        }
    }
}

@Composable
private fun RefFullRow(
    st: RefDetector.RefStatus,
    dl: DownloadCtl,
    ctx: android.content.Context,
    scope: kotlinx.coroutines.CoroutineScope,
    showLabel: Boolean = true,
    onDownloaded: () -> Unit
) {
    val label = if (showLabel) {
        refDisplayLabel(st.ref)
    } else {
        refUnitLabel(st.ref).ifBlank { refDisplayLabel(st.ref) }
    }
    Column(Modifier.fillMaxWidth()) {
        Text(
            (if (st.resolved) "✅ " else "⬇️ ") + label,
            fontWeight = FontWeight.SemiBold,
            style = MaterialTheme.typography.bodySmall
        )
        if (st.resolved) {
            Text(
                "No arquivo: ${st.fileName ?: "baixada"}",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.secondary
            )
        } else {
            if (st.hint.isNotBlank()) {
                Text(st.hint, style = MaterialTheme.typography.labelSmall)
            }
            Spacer(Modifier.height(4.dp))
            Column {
                TextButton(onClick = { dl.openPage(ctx, st.downloadUrl, onDownloaded) }) {
                    Text(if (!st.exact && st.probePub == null && st.apiPub == null) "Procurar edição" else "Baixar no site")
                }
                if (st.apiPub != null || st.probePub != null) {
                    TextButton(onClick = { dl.downloadDirect(ctx, scope, st, onDownloaded) }) { Text("Baixar direto") }
                }
            }
        }
        // T3 — verificação de conteúdo (independente de "edição baixada").
        st.snippet?.let { sn ->
            Text(
                "📖 Disponível: $sn",
                style = MaterialTheme.typography.labelSmall,
                // P2 (contraste): o amarelo primário dá 1.55:1 no tema claro;
                // secondary passa AA nos dois temas (5.38 / 6.97).
                color = MaterialTheme.colorScheme.secondary
            )
        }
        st.contentWarning?.let { w ->
            Text(
                w,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.error
            )
        }
    }
}

@Composable
private fun SourcesNeededCard(
    needed: CopilotViewModel.SourcesNeededUi,
    context: android.content.Context,
    scope: kotlinx.coroutines.CoroutineScope,
    downloadCtl: DownloadCtl?,
    onOpenLibrary: () -> Unit,
    onOpenEditor: () -> Unit,
    onReindex: () -> Unit,
    onRefresh: () -> Unit,
    onContinue: () -> Unit,
) {
    val refs = needed.refs
    val downloadSource = refs.firstOrNull { it.citation.action == SourceAction.DOWNLOAD }
    val indexSource = refs.firstOrNull { it.citation.action == SourceAction.REINDEX }
    val confirmSource = refs.firstOrNull { it.citation.action == SourceAction.CONFIRM }
    val waitSource = refs.firstOrNull {
        it.citation.action == SourceAction.WAIT || it.citation.action == SourceAction.OPEN
    }
    val downloadUrl = (downloadSource?.downloadUrl
        ?: downloadSource?.refStatus?.downloadUrl)?.takeIf { it.isNotBlank() }
    var expanded by remember(needed.question) { mutableStateOf(false) }

    Card(
        shape = RoundedCornerShape(12.dp),
        colors = CardDefaults.cardColors(
            // Aviso de apoio, não erro: o gate continua bloqueando a
            // resposta, mas sem dominar o composer.
            containerColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.45f),
        ),
        modifier = Modifier.fillMaxWidth().animateContentSize(),
    ) {
        Column(Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { expanded = !expanded }
                    .padding(horizontal = 12.dp, vertical = 10.dp)
                    .semantics {
                        contentDescription =
                            if (refs.size == 1) "1 fonte pendente" else "${refs.size} fontes pendentes"
                        stateDescription = if (expanded) "Detalhes abertos" else "Detalhes recolhidos"
                    },
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(
                    Icons.Default.Info,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.tertiary,
                    modifier = Modifier.size(18.dp),
                )
                Spacer(Modifier.width(8.dp))
                Column(Modifier.weight(1f)) {
                    Text(
                        if (refs.size == 1) "1 fonte pendente" else "${refs.size} fontes pendentes",
                        style = MaterialTheme.typography.labelLarge,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Text(
                        "Toque para revisar ou continuar.",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Icon(
                    Icons.Default.KeyboardArrowDown,
                    contentDescription = if (expanded) "Recolher" else "Ver detalhes",
                    modifier = Modifier
                        .size(20.dp)
                        .rotate(if (expanded) 180f else 0f),
                )
            }
            AnimatedVisibility(visible = expanded) {
                Column(
                    Modifier
                        .fillMaxWidth()
                        .padding(start = 12.dp, end = 12.dp, bottom = 10.dp),
                ) {
                    HorizontalDivider(
                        color = MaterialTheme.colorScheme.outlineVariant,
                        modifier = Modifier.padding(bottom = 8.dp),
                    )
                    Text(
                        "Sua pergunta cita fontes que ainda não estão prontas. " +
                            "Baixe, reindexe ou confirme a edição — ou continue sem ela.",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Spacer(Modifier.height(4.dp))
                    refs.take(4).forEach { source ->
                        Text(
                            "• ${source.ref}",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Text(
                            citationReason(source),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        if (source.citation.action != SourceAction.NONE) {
                            Text(
                                "Ação: ${actionLabel(source.citation.action)}",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.tertiary,
                            )
                        }
                    }
                    if (refs.size > 4) {
                        Text(
                            "+${refs.size - 4} outra(s)",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(2.dp),
                    ) {
                        if (downloadSource != null) {
                            TextButton(
                                onClick = {
                                    if (downloadCtl != null && downloadUrl != null) {
                                        downloadCtl.openPage(context, downloadUrl, onDone = onRefresh)
                                    } else {
                                        onOpenLibrary()
                                    }
                                },
                            ) { Text(if (downloadUrl != null) "Baixar no jw.org" else "Abrir Biblioteca") }
                            val st = downloadSource.refStatus
                            if (downloadCtl != null && st != null &&
                                (st.apiPub != null || st.probePub != null)
                            ) {
                                TextButton(
                                    onClick = {
                                        downloadCtl.downloadDirect(context, scope, st, onDone = onRefresh)
                                    },
                                ) { Text("Baixar direto") }
                            }
                        }
                        if (indexSource != null) {
                            TextButton(onClick = onReindex) { Text("Reindexar") }
                            if (indexSource.fileName?.endsWith(".jwpub", ignoreCase = true) == true) {
                                TextButton(onClick = onOpenLibrary) { Text("Baixar EPUB") }
                            }
                        }
                        if (confirmSource != null) {
                            TextButton(onClick = onOpenEditor) { Text("Corrigir referência") }
                        }
                        if (waitSource != null) {
                            TextButton(onClick = onOpenLibrary) { Text("Acompanhar") }
                        }
                    }
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(2.dp),
                    ) {
                        TextButton(onClick = onRefresh) { Text("Já baixei — atualizar") }
                        TextButton(onClick = onContinue) { Text("Continuar sem") }
                        TextButton(onClick = onOpenLibrary) { Text("Abrir Biblioteca") }
                    }
                }
            }
        }
    }
}

@Composable
private fun BasesBody(
    item: CopilotViewModel.ChatItem,
    dl: DownloadCtl,
    ctx: android.content.Context,
    onOpenLibrary: () -> Unit
) {
    if (item.text.isNotBlank()) Text(item.text)
    Spacer(Modifier.height(4.dp))
    item.slots.forEach { slot ->
        val pub = BASE_PUBS.firstOrNull { it.slot == slot }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                "• ${pub?.title ?: slot}",
                modifier = Modifier.weight(1f)
            )
            if (pub != null) {
                TextButton(onClick = { dl.openPage(ctx, pub.landingUrl) }) { Text("Baixar") }
                TextButton(onClick = {
                    ctx.startActivity(
                        android.content.Intent(
                            android.content.Intent.ACTION_VIEW,
                            android.net.Uri.parse(pub.downloadsUrl)
                        )
                    )
                }) { Text("Formatos") }
            }
        }
    }
    Spacer(Modifier.height(4.dp))
    TextButton(onClick = onOpenLibrary) { Text("Abrir Biblioteca") }
}

/**
 * 3.4 — chip de foco: lente do próximo turno, nunca filtro da conversa.
 * Mostra a posição dentro da nota e abre o seletor de tópicos.
 */
@Composable
private fun FocusChip(
    whole: Boolean,
    sectionIndex: Int?,
    sectionTotal: Int,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val label = when {
        whole -> "Discurso inteiro"
        sectionIndex != null && sectionTotal > 0 ->
            "Tópico $sectionIndex/$sectionTotal"
        else -> "Tópico"
    }
    AssistChip(
        onClick = onClick,
        label = { Text(label, maxLines = 1, overflow = TextOverflow.Ellipsis) },
        leadingIcon = {
            Icon(
                Icons.Default.KeyboardArrowDown,
                null,
                modifier = Modifier.size(16.dp),
            )
        },
        modifier = modifier,
    )
}

@Composable
private fun MessageFocusTag(label: String, fromMe: Boolean) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = if (fromMe) Arrangement.End else Arrangement.Start,
    ) {
        Text(
            label,
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
        )
    }
}

// ---------- #25-fix-c: navegação por swipe (pura/testável) ----------

/** Ação decidida por um gesto horizontal no corpo do chat. */
enum class SwipeAction { Next, Previous, None }

/**
 * Decide a ação do swipe: arrastar para a ESQUERDA avança (Next), para a
 * DIREITA volta (Previous); abaixo do threshold (em px), nada. Puro/testável.
 */
internal fun swipeTarget(totalDrag: Float, threshold: Float): SwipeAction = when {
    totalDrag < -threshold -> SwipeAction.Next
    totalDrag > threshold -> SwipeAction.Previous
    else -> SwipeAction.None
}

/**
 * Fatia 5 — linha compacta do contexto de prática. Só informa; as ações
 * continuam no card de próximo passo (com confirmação).
 */
@Composable
private fun PracticeContextStrip(snapshot: PracticeSnapshot) {
    Surface(
        color = MaterialTheme.colorScheme.surfaceVariant,
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp, vertical = 4.dp),
    ) {
        Text(
            "Prática · ${snapshot.contextLine}",
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
        )
    }
}

/**
 * UX-A11Y-2A — estado vazio do Modo simples.
 *
 * Uma ação principal por vez, sem "Ouvir" sem texto e sem jargão técnico.
 * Os três caminhos apenas preenchem o composer ou revelam atalhos; nada é
 * enviado automaticamente.
 */
@Composable
private fun SimpleModeEmptyState(
    onStartTopic: () -> Unit,
    onImproveText: () -> Unit,
    onShowShortcuts: () -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(
            "O que você quer preparar primeiro?",
            style = MaterialTheme.typography.titleMedium,
        )
        Text(
            "Escolha um caminho. Você pode escrever ou falar depois.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.secondary,
        )
        Button(
            onClick = onStartTopic,
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp),
        ) { Text("Preparar um tópico") }
        OutlinedButton(
            onClick = onImproveText,
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp),
        ) { Text("Melhorar meu texto") }
        TextButton(
            onClick = onShowShortcuts,
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp),
        ) { Text("Ver atalhos") }
    }
}
