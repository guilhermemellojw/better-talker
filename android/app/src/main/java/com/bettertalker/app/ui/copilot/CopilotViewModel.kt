package com.bettertalker.app.ui.copilot

import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import androidx.room.withTransaction
import com.bettertalker.app.data.copilot.ChatBiblicalSupport
import com.bettertalker.app.data.copilot.ChatRunState
import com.bettertalker.app.data.copilot.CardMetrics
import com.bettertalker.app.data.copilot.ChatNavAction
import com.bettertalker.app.data.copilot.ChatTurn
import com.bettertalker.app.data.copilot.DecisionPromptMemory
import com.bettertalker.app.data.copilot.DecisionPromptMemoryResult
import com.bettertalker.app.data.copilot.DecisionKind
import com.bettertalker.app.data.copilot.DecisionRecord
import com.bettertalker.app.data.copilot.DecisionState
import com.bettertalker.app.data.copilot.RemoveDecisionResult
import com.bettertalker.app.data.copilot.MINIMAL_MEMORY_MAX_CHARS
import com.bettertalker.app.data.copilot.asReconciliationHook
import com.bettertalker.app.data.copilot.loadDecisionPromptMemory
import com.bettertalker.app.data.copilot.NextStepSuggestion
import com.bettertalker.app.data.copilot.NoteLensSection
import com.bettertalker.app.data.copilot.SourceQuestionEvidence
import com.bettertalker.app.data.copilot.buildSourceQuestionBlock
import com.bettertalker.app.data.copilot.isSourceQuestionMessage
import com.bettertalker.app.data.copilot.sourceQuestionDriftRefs
import com.bettertalker.app.data.copilot.refDisplayLabel
import com.bettertalker.app.data.bible.RoomBiblePassageSource
import com.bettertalker.app.domain.bible.BiblePassageReader
import com.bettertalker.app.data.copilot.ResolvedChatNav
import com.bettertalker.app.data.copilot.nextStepSuggestion
import com.bettertalker.app.data.copilot.NoteSectionRef
import com.bettertalker.app.data.copilot.S34SectionRef
import com.bettertalker.app.data.copilot.resolveOratoryNoteSection
import com.bettertalker.app.data.copilot.explicitSectionNumber
import com.bettertalker.app.data.copilot.buildNoteLensBlock
import com.bettertalker.app.data.copilot.CardCapturedFrom
import com.bettertalker.app.data.copilot.CardInsertMode
import com.bettertalker.app.data.copilot.CardOrigin
import com.bettertalker.app.data.copilot.CardPayload
import com.bettertalker.app.data.copilot.cardTargetKey
import com.bettertalker.app.data.copilot.ConversationalReferentRecovery
import com.bettertalker.app.data.copilot.ConversationalReferentResolver
import com.bettertalker.app.data.copilot.MentorContinuityRouting
import com.bettertalker.app.data.copilot.PedagogicalContinuityBridge
import com.bettertalker.app.data.copilot.MentorTurnLifecycle
import com.bettertalker.app.data.copilot.CardStatus
import com.bettertalker.app.data.copilot.CardSuggestedAction
import com.bettertalker.app.data.copilot.CardTarget
import com.bettertalker.app.data.copilot.CardTargetKind
import com.bettertalker.app.data.copilot.canGateCard
import com.bettertalker.app.data.copilot.canInsertCard
import com.bettertalker.app.data.copilot.canReplaceCard
import com.bettertalker.app.data.copilot.replaceCardTextBlock
import com.bettertalker.app.data.copilot.supersededCardMessageIds
import com.bettertalker.app.data.copilot.applyUserPick
import com.bettertalker.app.data.copilot.cardTargetForNote
import com.bettertalker.app.data.copilot.cardTargetForSection
import com.bettertalker.app.data.copilot.capCardSummary
import com.bettertalker.app.data.copilot.extractCardText
import com.bettertalker.app.data.copilot.cleanOratoryResponse
import com.bettertalker.app.data.copilot.resolveCardStatus
import com.bettertalker.app.data.copilot.EvidenceMeta
import com.bettertalker.app.data.copilot.FOLLOW_UP_SUGGESTIONS
import com.bettertalker.app.data.copilot.FocusDestination
import com.bettertalker.app.data.copilot.FocusOrigin
import com.bettertalker.app.data.copilot.FocusSources
import com.bettertalker.app.data.copilot.isNewChatEntrySession
import com.bettertalker.app.data.copilot.resolveChatEntryFocus
import com.bettertalker.app.data.copilot.TurnPhase
import com.bettertalker.app.data.copilot.TurnUiState
import com.bettertalker.app.data.copilot.SourceFidelityGate
import com.bettertalker.app.data.copilot.ContentEligibilityGate
import com.bettertalker.app.data.copilot.DeliveryProvenance
import com.bettertalker.app.data.copilot.RewriteHandoff
import com.bettertalker.app.data.copilot.provenanceForMessage
import com.bettertalker.app.data.copilot.cancelledPayload
import com.bettertalker.app.data.copilot.contentForProvenance
import com.bettertalker.app.data.copilot.isCancelledTurn
import com.bettertalker.app.data.copilot.QUICK_ACTIONS
import com.bettertalker.app.data.copilot.buildTurnContext
import com.bettertalker.app.data.copilot.applyStructurePartMessage
import com.bettertalker.app.data.copilot.clipboardMatches
import com.bettertalker.app.data.copilot.contextLabel
import com.bettertalker.app.data.copilot.friendlyChatError
import com.bettertalker.app.data.copilot.generationTelemetry
import com.bettertalker.app.data.copilot.inferIntent
import com.bettertalker.app.data.copilot.ProposalGateAction
import com.bettertalker.app.data.copilot.isShortProposalAnswer
import com.bettertalker.app.data.copilot.proposalAnswerIsNo
import com.bettertalker.app.data.copilot.proposalAnswerIsYes
import com.bettertalker.app.data.copilot.proposalGateAction
import com.bettertalker.app.data.copilot.SourceGate
import com.bettertalker.app.data.copilot.SourceGateDecision
import com.bettertalker.app.data.copilot.proposalSummaryText
import com.bettertalker.app.data.copilot.MAX_SELECTION_CHARS
import com.bettertalker.app.data.copilot.OutlineStructureContext
import com.bettertalker.app.data.copilot.OutlineDiagnosis
import com.bettertalker.app.data.copilot.DiagnosisLevel
import com.bettertalker.app.data.copilot.DiagnosisSourceCounts
import com.bettertalker.app.data.copilot.OutlineDiagnosisAnalyzer
import com.bettertalker.app.data.copilot.OutlineDiagnosisInputBuilder
import com.bettertalker.app.data.copilot.OutlineDiagnosisCodec
import com.bettertalker.app.data.copilot.diagnosisFromPayload
import com.bettertalker.app.data.copilot.PointCoachingAnalyzer
import com.bettertalker.app.data.copilot.PointCoachingCodec
import com.bettertalker.app.data.copilot.PointCoachingInput
import com.bettertalker.app.data.copilot.PointCoachingReport
import com.bettertalker.app.data.copilot.pointCoachingFromPayload
import com.bettertalker.app.data.copilot.PointReviewAnalyzer
import com.bettertalker.app.data.copilot.PointReviewCodec
import com.bettertalker.app.data.copilot.PointReviewInput
import com.bettertalker.app.data.copilot.PointReviewNextStep
import com.bettertalker.app.data.copilot.PointReviewReport
import com.bettertalker.app.data.copilot.PointReviewQualityContext
import com.bettertalker.app.data.copilot.PointReviewQualityParser
import com.bettertalker.app.data.copilot.PointRewriteTargetDecision
import com.bettertalker.app.data.copilot.PointRewriteTargetScope
import com.bettertalker.app.data.copilot.NoteSectionSnapshot
import com.bettertalker.app.data.copilot.PointQualityStatus
import com.bettertalker.app.data.copilot.POINT_REVIEW_QUALITY_SCHEMA
import com.bettertalker.app.data.copilot.buildPointReviewQualityPrompts
import com.bettertalker.app.data.copilot.buildPointReviewRewritePrompts
import com.bettertalker.app.data.copilot.decidePointRewriteTarget
import com.bettertalker.app.data.copilot.extractPointRewriteText
import com.bettertalker.app.data.copilot.isPointRewriteRequest
import com.bettertalker.app.data.copilot.matchS34SectionForPoint
import com.bettertalker.app.data.copilot.pointQualitySkipReason
import com.bettertalker.app.data.copilot.pointReviewDraftText
import com.bettertalker.app.data.copilot.pointReviewDraftWordCount
import com.bettertalker.app.data.copilot.pointReviewTextHash
import com.bettertalker.app.data.copilot.pointReviewWordCount
import com.bettertalker.app.data.copilot.refersToPreviousDraft
import com.bettertalker.app.data.copilot.requestedReductionPercent
import com.bettertalker.app.data.copilot.shouldClarifySubPointRewrite
import com.bettertalker.app.data.copilot.validatePointRewrite
import com.bettertalker.app.data.copilot.shouldApplyPointQuality
import com.bettertalker.app.data.copilot.shouldRequestPointQuality
import com.bettertalker.app.data.copilot.pointReviewFromPayload
import com.bettertalker.app.data.util.TextStatus
import com.bettertalker.app.data.copilot.provenanceSummary
import com.bettertalker.app.data.copilot.validateOutgoingMessage
import com.bettertalker.app.data.db.AppDatabase
import com.bettertalker.app.data.db.AttachmentEntity
import com.bettertalker.app.data.db.ChatEntity
import com.bettertalker.app.data.db.OutlineEntity
import com.bettertalker.app.data.db.RoomTransactionRunner
import com.bettertalker.app.data.db.SpeechSectionEntity
import com.bettertalker.app.data.db.toDomain
import com.bettertalker.app.data.db.toEntity
import com.bettertalker.app.data.domain.ContextPack
import com.bettertalker.app.data.edit.CopilotEditProposal
import com.bettertalker.app.data.edit.hashText
import com.bettertalker.app.data.edit.EditBlock
import com.bettertalker.app.data.edit.EditOperation
import com.bettertalker.app.data.edit.EditProposalMode
import com.bettertalker.app.data.edit.applyEditProposal
import com.bettertalker.app.data.edit.parseEditProposal
import com.bettertalker.app.data.edit.renderAfterText
import com.bettertalker.app.data.edit.stripHtmlToText
import com.bettertalker.app.data.edit.validateEditProposal
import com.bettertalker.app.data.llm.GroundednessVerifier
import com.bettertalker.app.data.llm.LlmAction
import com.bettertalker.app.data.llm.LlmRequest
import com.bettertalker.app.data.llm.DefaultProviderSource
import com.bettertalker.app.data.llm.ProviderFactory
import com.bettertalker.app.data.llm.ProviderSource
import com.bettertalker.app.data.llm.ProviderError
import com.bettertalker.app.data.llm.ResponseFormat
import com.bettertalker.app.data.llm.DeepSeekProvider
import com.bettertalker.app.data.copilot.ProviderErrorCode
import com.bettertalker.app.data.llm.VerificationCategory
import com.bettertalker.app.data.llm.VerificationMetrics
import com.bettertalker.app.data.llm.VerificationResult
import com.bettertalker.app.data.planning.RoomReferenceResolver
import com.bettertalker.app.data.prefs.SettingsStore
import com.bettertalker.app.domain.planning.ReferenceResolver
import com.bettertalker.app.data.repo.NotesRepository
import com.bettertalker.app.data.verify.TextVerification
import com.bettertalker.app.data.verify.verifyText
import com.bettertalker.app.data.repo.CopilotRepository
import com.bettertalker.app.data.repo.DecisionMemoryRepository
import com.bettertalker.app.data.repo.IdeaCard
import com.bettertalker.app.data.repo.ImportException
import com.bettertalker.app.data.repo.MIN_RELEVANT_HITS
import com.bettertalker.app.data.repo.OutlineRepository
import com.bettertalker.app.data.repo.OutlineImportService
import com.bettertalker.app.data.repo.ScopedHit
import com.bettertalker.app.data.repo.childTitles
import com.bettertalker.app.data.s34.S34ImportHook
import com.bettertalker.app.data.s34.S34Document
import com.bettertalker.app.data.s34.S34Section
import com.bettertalker.app.data.s34.S34RefType
import com.bettertalker.app.data.s34.normalizeBibleBookName
import com.bettertalker.app.data.util.BASE_PUBS
import com.bettertalker.app.data.util.BasePub
import com.bettertalker.app.data.util.ChatCodec
import com.bettertalker.app.data.util.ChatIntent
import com.bettertalker.app.data.util.DocExtractors
import com.bettertalker.app.data.util.EditionStatus
import com.bettertalker.app.data.util.HtmlInlineSanitizer
import com.bettertalker.app.data.util.NoteRefs
import com.bettertalker.app.data.util.NoteRefsCollector
import com.bettertalker.app.data.util.NoteSource
import com.bettertalker.app.data.util.NoteSources
import com.bettertalker.app.data.util.SourceStatus
import com.bettertalker.app.data.util.OutlineParser
import com.bettertalker.app.data.util.OutlineSection
import com.bettertalker.app.data.util.ParsedOutline
import com.bettertalker.app.data.util.PasteKind
import com.bettertalker.app.data.util.PastePlan
import com.bettertalker.app.data.util.PasteTextNormalizer
import com.bettertalker.app.data.util.PastedOutlineAnalyzer
import com.bettertalker.app.data.util.PublicationDetector
import com.bettertalker.app.data.util.RefDetector
import com.bettertalker.app.data.util.S34Detector
import com.bettertalker.app.data.util.detectKind
import com.bettertalker.app.data.util.extractSnippet
import com.bettertalker.app.data.util.htmlToPlainText
import com.bettertalker.app.data.util.materialMinutesOf
import com.bettertalker.app.data.util.newId
import com.bettertalker.app.data.util.parseInsertSnippet
import com.bettertalker.app.data.util.planPaste
import com.bettertalker.app.data.util.snippetLabel
import com.bettertalker.app.data.util.stripInternalTags
import com.bettertalker.app.data.util.stripMetaPreamble
import com.bettertalker.app.data.util.stripPromptTags
import com.bettertalker.app.domain.speech.toJson
import com.bettertalker.app.data.util.vmRejectionMessage
import com.bettertalker.app.data.planning.truncateIfCut
import com.bettertalker.app.data.planning.OutlineGeneratorImpl
import com.bettertalker.app.data.planning.OutlineProposerFactory
import com.bettertalker.app.data.planning.OUTLINE_JSON_CHAT_FALLBACK
import com.bettertalker.app.data.planning.looksLikeOutlineJson
import com.bettertalker.app.domain.planning.Audience
import com.bettertalker.app.domain.planning.Dossier
import com.bettertalker.app.domain.planning.OutlineAngle
import com.bettertalker.app.domain.planning.OutlineGenerationRequest
import com.bettertalker.app.domain.planning.OutlineProposal
import com.bettertalker.app.domain.planning.OutlineProposalValidator
import com.bettertalker.app.domain.planning.PublicationRef
import com.bettertalker.app.domain.planning.SectionPlan
import com.bettertalker.app.domain.planning.LongTextResolution
import com.bettertalker.app.domain.planning.LongTextScope
import com.bettertalker.app.domain.planning.OutputBudget
import com.bettertalker.app.domain.planning.longTextKindOf
import com.bettertalker.app.domain.planning.longTextRequestFor
import com.bettertalker.app.domain.planning.minutesMismatchNotice
import com.bettertalker.app.domain.planning.requestedMinutesIn
import com.bettertalker.app.data.copilot.generationTelemetry
import com.bettertalker.app.data.copilot.OratoryGeneration
import com.bettertalker.app.ui.editor.ChatContext
import com.bettertalker.app.ui.editor.DraftTarget
import com.bettertalker.app.ui.editor.SectionUiState
import com.bettertalker.app.ui.editor.roleLabel
import com.bettertalker.app.ui.editor.totalTextTargets
import com.bettertalker.app.domain.speech.DiscourseType
import com.bettertalker.app.domain.speech.SpeechSection
import com.bettertalker.app.domain.speech.OutlineConversion
import com.bettertalker.app.domain.speech.OutlineConverter
import com.bettertalker.app.domain.speech.SectionRole
import com.bettertalker.app.domain.speech.SubPoint
import com.bettertalker.app.domain.speech.canonicalPublicationSymbol
import kotlinx.coroutines.Job
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.onStart
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong

data class InsertRequest(
    val text: String,
    val heading: String?,
    /** T5: tópico escolhido no seletor do card (null = alvo em foco/legado). */
    val targetSectionId: String? = null,
    val nonce: Long = System.nanoTime(),
)

/**
 * T1 — corpus efetivamente injetado no prompt do turno (CONTENT + TRAINING +
 * estrutura do S-34: objetivo, conteúdo do ponto focado, subpontos e refs).
 * É contra ele que o pós-filtro de alucinação do chat confere a resposta.
 * [extra] — T3 (acesso bíblico): textos resolvidos FORA do pack (ex.:
 * versículos citados na pergunta). Puro/testável.
 */
/**
 * Compatibilidade legada: retorna textos de contexto não conversacionais para
 * o verificador. Não inclui pergunta, histórico, memória ou hipóteses do
 * usuário. O resultado é usado para fidelidade de citações/refs/números, não
 * como prova factual autônoma.
 */
fun verificationCorpus(
    turnContext: com.bettertalker.app.data.copilot.ChatTurnContext,
    extra: List<String> = emptyList(),
): List<String> = verificationCorpus(
    turnContext = turnContext,
    documentarySources = emptyList(),
    structuralExtras = extra,
)

/**
 * TRUST-1A2 — corpus derivado de proveniência explícita. O verificador legado
 * recebe apenas textos não conversacionais; a evidência documental fica
 * disponível separadamente via [documentaryEvidenceCorpus].
 */
fun verificationCorpus(
    turnContext: com.bettertalker.app.data.copilot.ChatTurnContext,
    documentarySources: List<com.bettertalker.app.data.copilot.RecoveredDocument> = emptyList(),
    structuralExtras: List<String> = emptyList(),
): List<String> {
    val items = mutableListOf<com.bettertalker.app.data.copilot.EvidenceItem>()
    turnContext.pack.contentSources.forEach { source ->
        if (source.text.isNotBlank()) {
            items += com.bettertalker.app.data.copilot.EvidenceItem(
                id = source.id,
                reference = source.reference,
                provenance = com.bettertalker.app.data.copilot.EvidenceProvenance(
                    sourceId = source.id,
                    category = com.bettertalker.app.data.copilot.EvidenceCategory.CONTENT,
                    documentUnit = source.section ?: source.publication,
                    recoveredText = source.text,
                    resolved = true,
                    waived = false,
                ),
            )
        }
    }
    turnContext.pack.trainingSources.forEach { source ->
        if (source.text.isNotBlank()) {
            items += com.bettertalker.app.data.copilot.EvidenceItem(
                id = source.id,
                reference = source.reference,
                provenance = com.bettertalker.app.data.copilot.EvidenceProvenance(
                    sourceId = source.id,
                    category = com.bettertalker.app.data.copilot.EvidenceCategory.TRAINING,
                    documentUnit = source.section ?: source.publication,
                    recoveredText = source.text,
                    resolved = true,
                    waived = false,
                ),
            )
        }
    }
    turnContext.structural?.let { s ->
        s.objective?.let { if (it.isNotBlank()) items += structuralItem("objective", it) }
        s.currentSection?.let { sec ->
            if (sec.content.isNotBlank()) items += structuralItem("section:${sec.id}", sec.content)
            sec.subsections.forEach { sub ->
                if (sub.content.isNotBlank()) items += structuralItem("subsection:${sub.id}", sub.content)
                sub.references.forEach { ref ->
                    if (ref.rawText.isNotBlank()) {
                        items += structuralItem("ref:${ref.rawText}", ref.rawText, resolved = false)
                    }
                }
            }
            sec.references.forEach { ref ->
                if (ref.rawText.isNotBlank()) {
                    items += structuralItem("ref:${ref.rawText}", ref.rawText, resolved = false)
                }
            }
        }
    }
    documentarySources.forEach { source ->
        items += com.bettertalker.app.data.copilot.EvidenceItem(
            id = source.sourceId,
            reference = source.reference,
            provenance = com.bettertalker.app.data.copilot.EvidenceProvenance(
                sourceId = source.sourceId,
                category = com.bettertalker.app.data.copilot.EvidenceCategory.CONTENT,
                documentUnit = source.documentUnit,
                recoveredText = source.text,
                resolved = source.resolved,
                waived = source.waived,
            ),
        )
    }
    structuralExtras.filter { it.isNotBlank() }.forEachIndexed { index, text ->
        items += structuralItem("structural-extra-$index", text)
    }
    val corpus = com.bettertalker.app.data.copilot.EvidenceCorpus(items)
    // Apenas evidência documental é elegível para verificação factual.
    // Contexto estrutural/método pode servir a fidelidade, mas não autoriza
    // afirmação bíblica, doutrinal ou histórica.
    return corpus.documentaryTexts().filter { it.isNotBlank() }
}

/**
 * TRUST-1A2 — evidência documental isolada, para TRUST-2 e auditoria.
 * Não deve ser usada como corpus do verificador legado sem considerar fidelidade.
 */
internal fun documentaryEvidenceCorpus(
    turnContext: com.bettertalker.app.data.copilot.ChatTurnContext,
    documentarySources: List<com.bettertalker.app.data.copilot.RecoveredDocument> = emptyList(),
): com.bettertalker.app.data.copilot.EvidenceCorpus {
    val items = mutableListOf<com.bettertalker.app.data.copilot.EvidenceItem>()
    turnContext.pack.contentSources.forEach { source ->
        if (source.text.isNotBlank()) {
            items += com.bettertalker.app.data.copilot.EvidenceItem(
                id = source.id,
                reference = source.reference,
                provenance = com.bettertalker.app.data.copilot.EvidenceProvenance(
                    sourceId = source.id,
                    category = com.bettertalker.app.data.copilot.EvidenceCategory.CONTENT,
                    documentUnit = source.section ?: source.publication,
                    recoveredText = source.text,
                    resolved = true,
                    waived = false,
                ),
            )
        }
    }
    documentarySources.forEach { source ->
        items += com.bettertalker.app.data.copilot.EvidenceItem(
            id = source.sourceId,
            reference = source.reference,
            provenance = com.bettertalker.app.data.copilot.EvidenceProvenance(
                sourceId = source.sourceId,
                category = com.bettertalker.app.data.copilot.EvidenceCategory.CONTENT,
                documentUnit = source.documentUnit,
                recoveredText = source.text,
                resolved = source.resolved,
                waived = source.waived,
            ),
        )
    }
    return com.bettertalker.app.data.copilot.EvidenceCorpus(items)
}

private fun structuralItem(id: String, text: String, resolved: Boolean = true): com.bettertalker.app.data.copilot.EvidenceItem =
    com.bettertalker.app.data.copilot.EvidenceItem(
        id = id,
        reference = id,
        provenance = com.bettertalker.app.data.copilot.EvidenceProvenance(
            sourceId = id,
            category = com.bettertalker.app.data.copilot.EvidenceCategory.STRUCTURAL,
            recoveredText = text,
            resolved = resolved,
            waived = false,
        ),
    )

/**
 * 1C.2.0 — corpus do chat remoto. Recebe explicitamente apenas o bloco de
 * EVIDÊNCIAS (sem memória e sem abordagem de redação). A assinatura não
 * aceita o bloco de memória: isso impede que uma decisão/preferência entre
 * no verificador por engano. Puro/testável.
 */
internal fun chatVerificationCorpus(
    turnContext: com.bettertalker.app.data.copilot.ChatTurnContext,
    evidenceContextBlock: String?,
    documentarySources: List<com.bettertalker.app.data.copilot.RecoveredDocument> = emptyList(),
    structuralExtras: List<String> = emptyList(),
): List<String> = verificationCorpus(
    turnContext = turnContext,
    documentarySources = documentarySources,
    structuralExtras = listOfNotNull(evidenceContextBlock) + structuralExtras,
)

/**
 * Fase 2 — refs bíblicas da seção atual do S-34 (ponto + subpontos), sem
 * duplicar. Puro/testável.
 */
internal fun structuralBibleRefs(
    turnContext: com.bettertalker.app.data.copilot.ChatTurnContext,
): List<String> = buildList {
    val sec = turnContext.structural?.currentSection ?: return@buildList
    sec.references.filter { it.type == S34RefType.BIBLE }.forEach { add(it.rawText) }
    sec.subsections.forEach { sub ->
        sub.references.filter { it.type == S34RefType.BIBLE }.forEach { add(it.rawText) }
    }
}.map { it.trim() }.filter { it.isNotBlank() }.distinct()

/**
 * Fase 2 — resolve refs bíblicas em linhas `[ref] texto` para o corpus do
 * verifier. Injetável (fake nos testes); refs não resolvidas são omitidas.
 */
internal suspend fun resolveBibleDocuments(
    refs: List<String>,
    resolver: ReferenceResolver,
): List<com.bettertalker.app.data.copilot.RecoveredDocument> =
    refs.mapNotNull { ref ->
        com.bettertalker.app.data.copilot.recoveredDocumentFromResolvedBible(
            ref,
            resolver.resolveBible(ref),
        )
    }

/**
 * T3 (acesso bíblico) — linhas "ref + texto" para o CORPUS do gate: cobre a
 * ref citada e o texto para o pós-filtro de citações. [rawQuestion] adiciona
 * os aliases usados na pergunta ("jer. 29:11"): o modelo repete a forma do
 * usuário e o pós-check compara livro+cap+versos normalizados — sem isso, a
 * forma escrita dispara o aviso falso "versículo fora dos trechos" mesmo com
 * o versículo injetado. Puro/testável.
 */
fun questionVerseLines(verses: List<ScopedHit>): List<String> =
    verses.map { "[${it.passage.ref}] ${it.passage.text}" }

fun questionVerseAliases(rawQuestion: String): List<String> =
    RefDetector.detectBible(rawQuestion)
        .map { "${it.bookNorm} ${it.chapter} ${it.verse}" }
        .distinct()

/**
 * Corpus documental do modo fonte: apenas passagens recuperadas, sem o bloco
 * composto nem o texto da pergunta.
 */
fun sourceQuestionVerificationCorpus(
    questionPubs: List<String>,
    questionVerses: List<String>,
    bibleChapterVerses: List<String>,
): List<String> = (questionPubs + questionVerses + bibleChapterVerses)
    .filter { it.isNotBlank() }

/**
 * T3 (acesso bíblico) — bloco "## TEXTOS BÍBLICOS (referências da pergunta)"
 * com o texto literal dos versículos citados NA MENSAGEM. Vazio = não injeta
 * (P4: nunca varrer a Bíblia sem citação). Puro/testável.
 */
fun questionBibleBlock(verses: List<ScopedHit>): String {
    if (verses.isEmpty()) return ""
    val lines = verses.map { v ->
        val ref = v.passage.ref.ifBlank { "?" }
        "- $ref: \"${v.passage.text.take(MAX_QUESTION_VERSE_CHARS)}\""
    }
    return "## TEXTOS BÍBLICOS (referências da pergunta)\n" + lines.joinToString("\n")
}

/** Teto por versículo no bloco da pergunta (o prompt trunca de novo). */
const val MAX_QUESTION_VERSE_CHARS = 600

/**
 * T1 (expert em publicações) — bloco "## TRECHOS DE PUBLICAÇÕES (referências
 * da pergunta)" com o texto literal dos trechos citados NA MENSAGEM. Espelho
 * do bloco bíblico. Vazio = não injeta. Puro/testável.
 */
fun questionPublicationBlock(pubs: List<ScopedHit>): String {
    if (pubs.isEmpty()) return ""
    val lines = pubs.map { p ->
        val ref = p.passage.ref.ifBlank { "?" }
        "- $ref: \"${p.passage.text.take(MAX_QUESTION_PUB_CHARS)}\""
    }
    return "## TRECHOS DE PUBLICAÇÕES (referências da pergunta)\n" + lines.joinToString("\n")
}

/** Teto por trecho de publicação no bloco da pergunta (o prompt trunca de novo). */
const val MAX_QUESTION_PUB_CHARS = 600

/**
 * T3 — dossiê (contexto do tópico) + versículos da pergunta; null quando não
 * há nada a injetar. T1 (publicações): [pubs] entra depois da Bíblia.
 * Puro/testável.
 */
fun combineContextBlocks(
    dossierBlock: String?,
    verses: List<ScopedHit>,
    pubs: List<ScopedHit> = emptyList(),
): String? {
    val bible = questionBibleBlock(verses).takeIf { it.isNotBlank() }
    val pubBlock = questionPublicationBlock(pubs).takeIf { it.isNotBlank() }
    return listOfNotNull(dossierBlock?.takeIf { it.isNotBlank() }, bible, pubBlock)
        .joinToString("\n\n")
        .ifBlank { null }
}

/**
 * T2 — aviso não bloqueante de citações (padrão "⚠️ Revise"). `null` quando ok.
 * Consome o verificador existente [com.bettertalker.app.data.ai.checkCitations].
 * Puro/testável.
 */
fun citationRevisionNotice(text: String, corpus: List<String>): String? {
    val check = com.bettertalker.app.data.ai.checkCitations(text, corpus)
    if (check.ok) return null
    return "⚠️ Revise: " + check.violations.first()
}

private fun categoryLabel(category: VerificationCategory, count: Int): String = when (category) {
    VerificationCategory.QUOTE -> if (count == 1) "1 citação" else "$count citações"
    VerificationCategory.REF -> if (count == 1) "1 referência" else "$count referências"
    VerificationCategory.VERSE -> if (count == 1) "1 versículo" else "$count versículos"
    VerificationCategory.NUMBER -> if (count == 1) "1 número" else "$count números"
}

/**
 * Aviso ÚNICO do chat (warn-only): o texto é mantido; a linha resume o que
 * foi sinalizado e o que a checagem de citações viu, sem repetir o aviso
 * genérico de remoção. Puro/testável.
 */
fun chatVerificationNotice(
    text: String,
    corpus: List<String>,
    result: VerificationResult,
): String? {
    val flags = result.metrics.flaggedByCategory.toMutableMap()
    // 3: falas de role-play (Morador/Publicador) não contam como citação;
    // o texto já é mantido pelo warn-only. Só a categoria QUOTE é descontada.
    val rolePlayQuotes = com.bettertalker.app.data.ai.rolePlayQuoteCount(text, result.removed)
    if (rolePlayQuotes > 0) {
        val remaining = (flags[VerificationCategory.QUOTE] ?: 0) - rolePlayQuotes
        if (remaining > 0) flags[VerificationCategory.QUOTE] = remaining
        else flags.remove(VerificationCategory.QUOTE)
    }
    val check = com.bettertalker.app.data.ai.checkCitations(text, corpus)
    val reasons = buildList {
        if (flags.isNotEmpty()) {
            val total = flags.values.sum()
            val head = if (total == 1) "1 trecho sinalizado" else "$total trechos sinalizados"
            val parts = flags.entries
                .sortedBy { it.key.name }
                .joinToString(", ") { categoryLabel(it.key, it.value) }
            add("$head: $parts")
        }
        if (!check.ok) {
            add("há citação(ões)/versículo(s) fora dos trechos")
        }
    }
    if (reasons.isEmpty()) return null
    return "⚠️ Revise: " + reasons.joinToString("; ") + ". O texto foi mantido."
}

/** Resultado da política do chat: texto intacto + aviso único (se houver). */
data class ChatVerificationOutcome(
    val result: VerificationResult,
    val notice: String?,
) {
    val text: String get() = result.text
}

/**
 * Política do chat remoto: warn-only, texto sempre intacto e um único aviso.
 * Pura/testável — o ViewModel só publica o resultado.
 */
fun verifyChatText(text: String, corpus: List<String>): ChatVerificationOutcome {
    val result = GroundednessVerifier.verify(text, corpus, warnOnly = true)
    // P5 — deduplicação TIPADA: só as citações efetivamente removidas/sinalizadas
    // pelo verificador anterior são consideradas cobertas. Role-play é excluído
    // pela mesma regra certificada de CitationCheck. Conjunto vazio NÃO significa
    // "sem achados" — apenas que nada foi previamente coberto.
    val coveredQuotes = result.removed
        .flatMap(GroundednessVerifier::factualQuotes)
        .filterNot { quote ->
            val opening = listOf("\"$quote\"", "“$quote”")
                .mapNotNull { text.indexOf(it).takeIf { at -> at >= 0 } }
                .minOrNull() ?: -1
            opening >= 0 && com.bettertalker.app.data.ai.isRolePlayQuote(text, opening)
        }
        .toSet()
    // TRUST-P0A — Fail-safe bíblico: citações sem suporte documental são
    // sinalizadas via `notice` — nunca reescritas no texto (warn-only).
    return ChatVerificationOutcome(
        result = result,
        notice = ChatBiblicalSupport.noticeWithBiblicalSafety(
            existingNotice = chatVerificationNotice(text, corpus, result),
            answer = text,
            corpus = corpus,
            existingUnsupportedQuotes = coveredQuotes,
        ),
    )
}

/**
 * BETA-TRUST/P1 — versão de ENTREGA. Diferente do modo aviso, o texto que
 * chega ao histórico, ao rascunho ou à área de transferência nunca contém
 * afirmação bíblica sem fonte local verificável.
 *
 * `questionRefs` são as refs citadas na pergunta: explicam a referência, mas
 * NÃO autorizam citação literal sem o texto TNM/publicação recuperado.
 */
fun verifyChatTextForDelivery(
    text: String,
    corpus: List<String>,
    questionRefs: List<String> = emptyList(),
): ChatVerificationOutcome {
    val gated = ContentEligibilityGate.forFinalAnswer(text, corpus, questionRefs)
    if (!gated.allowed) {
        return ChatVerificationOutcome(
            VerificationResult("", gated.removed, VerificationMetrics()),
            gated.notice,
        )
    }
    val strict = GroundednessVerifier.verify(gated.text, corpus, warnOnly = false)
    val clean = strict.text
        .removeSuffix(GroundednessVerifier.REMOVAL_NOTICE)
        .trimEnd()
    val reasons = buildList {
        gated.notice?.removePrefix("⚠️ ")?.let { add(it) }
        if (strict.hasRemovals) add("trechos sem apoio no acervo removidos")
    }
    val notice = reasons.takeIf { it.isNotEmpty() }
        ?.joinToString("; ")
        ?.let { "⚠️ Revise: $it." }
    return ChatVerificationOutcome(
        VerificationResult(
            text = clean,
            removed = gated.removed + strict.removed,
            metrics = strict.metrics,
        ),
        notice,
    )
}

/**
 * #11-fix: orçamento de saída do chat — maior quando a pergunta cita refs do
 * acervo (o modelo vai citar 600 chars + comentar; 1000 é apertado). Puro.
 *
 * exp/chat-quality (2026-10-21): 1000 tokens devolviam fragmento (37 chars,
 * finish=length). Base sobe para 2048 e 4096 quando há fontes resolvidas.
 */
internal fun answerOutputBudget(hasResolvedRefs: Boolean): Int =
    com.bettertalker.app.domain.planning.OutputBudget.chat(hasResolvedRefs)

/**
 * J05 — linha bíblica já recuperada e rotulada. Nenhuma interpretação é
 * inferida: apenas o trecho literal devolvido pelo índice TNM autorizado.
 */
internal data class RetrievedBibleLine(
    val reference: String,
    val labeledExcerpt: String,
    /** P2: o texto recuperado foi recortado em 220 caracteres. */
    val truncated: Boolean = false,
)

internal fun retrievedBibleBlock(lines: List<RetrievedBibleLine>): String =
    lines.joinToString("\n") { line ->
        val cut = if (line.truncated) " [recorte em 220 caracteres]" else ""
        "${line.labeledExcerpt}$cut — ${line.reference}"
    }

/**
 * P2 — leitura direta é reconhecida SOMENTE por verbo de leitura inequívoco
 * + referência bíblica. Explicação, aplicação e significado NÃO são leitura.
 */
internal fun isDirectBibleRead(topic: String): Boolean {
    if (RefDetector.detectBible(topic).isEmpty()) return false
    val direct = Regex(
        """(?i)\b(leia|ler|leiam|mostre|mostra|reproduza|copie|c[oó]pie|texto[ ]de|o[ ]que[ ]diz|o[ ]que[ ]est[aá][ ]escrito)\b""",
    )
    return direct.containsMatchIn(topic)
}

/**
 * P21 (P20-D1) — leitura literal da TNM NÃO depende de esboço vinculado.
 *
 * Tarefas que realmente precisam de material da nota (explicar, aplicar,
 * gerar ideias) continuam exigindo vínculo. Este gate é puro e testável.
 */
internal fun askRequiresOutline(topic: String): Boolean = !isDirectBibleRead(topic)

/**
 * P36 — apenas perguntas que não são leitura literal, explicação/resumo nem
 * trazem referência bíblica dependem de esboço para responder do acervo.
 * Puro/testável; explicações dependem de geração, leitura literal não.
 */
internal fun requiresOutlineForAsk(topic: String): Boolean =
    !isDirectBibleRead(topic) &&
        !isProviderExplanationRequest(topic) &&
        com.bettertalker.app.data.util.RefDetector.detectBible(topic).isEmpty()

internal fun isProviderExplanationRequest(text: String): Boolean {
    val t = text.lowercase()
    return Regex(
        """\b(explica|explique|explicação|explicacao|detalha|detalhe|resuma|resumo|elabora|elabore)\b""",
    ).containsMatchIn(t)
}

/** P36 — linguagem simples; não menciona esboço nem inventa conteúdo bíblico. */
internal fun providerUnavailableExplanationMessage(): String =
    "Para explicar com a IA, configure uma chave na tela IA. " +
        "Sem chave, consigo apenas ler o texto bíblico literal se você pedir."

/** P2 — seam REAL usado por `answerAsk`: ref exata → TNM indexada → rótulo. */
internal fun retrieveBibleForAsk(
    topic: String,
    textsByReference: Map<String, List<String>>,
): List<RetrievedBibleLine> = buildList {
    for (b in RefDetector.detectBible(topic).take(2)) {
        val reference = "${b.label} ${b.chapter}:${b.verse}"
        for (text in textsByReference[reference].orEmpty()) {
            val truncated = text.length > BIBLE_EXCERPT_LIMIT
            val excerpt = text.take(BIBLE_EXCERPT_LIMIT)
            val rotulo = ChatBiblicalSupport.retrievedExcerpt("TNM", excerpt) ?: continue
            add(RetrievedBibleLine(reference, rotulo, truncated))
        }
    }
}

private const val BIBLE_EXCERPT_LIMIT = 220

/**
 * J05/P2 — corpo determinístico de `answerAsk`. A recuperação bíblica
 * explícita é independente de publicações temáticas. Leitura direta
 * satisfeita entrega apenas o trecho literal: sem guia, sem bases, sem
 * matéria e sem oferta automática de geração de ideias.
 */
internal fun answerAskBody(
    topic: String,
    thematicHitCount: Int,
    contentHitCount: Int,
    bibleBlock: String,
    missingDetail: String,
    contentLines: List<String>,
    simplify: Boolean,
    directRead: Boolean = false,
): String {
    if (directRead && bibleBlock.isNotBlank()) return bibleBlock.trim()
    val prefix = if (bibleBlock.isBlank()) "" else "$bibleBlock\n\n"
    if (thematicHitCount == 0) {
        val head = if (prefix.isEmpty())
            "Não encontrei trechos sobre “$topic” nos materiais baixados."
        else
            "Não encontrei matéria temática sobre “$topic” nos materiais baixados."
        return prefix + head + missingDetail
    }
    if (contentHitCount == 0) {
        val head = if (prefix.isEmpty())
            "Sobre “$topic”, só tenho as publicações-guia (estrutura, não matéria). " +
                "Baixe no site a matéria citada no esboço para eu responder com ela."
        else
            "Sobre “$topic”, só tenho as publicações-guia (estrutura, não matéria) " +
                "nos materiais baixados."
        return prefix + head
    }
    val sb = StringBuilder("Sobre “$topic”, nos seus materiais:\n")
    if (prefix.isNotEmpty()) sb.append("\n$bibleBlock\n")
    contentLines.take(4).forEachIndexed { i, line ->
        sb.append("\n${i + 1}. $line\n")
    }
    sb.append("\nQuer que eu gere ideias com isso? Diga a seção.")
    val body = sb.toString().trim()
    return if (simplify) simplifyPedagogicalText(body) else body
}

/**
 * P2 — plano compartilhado por `answerAsk`: corpo e decisão de postar o card
 * de bases ausentes. Testável com dados de recuperação simulados, sem Room.
 */
internal data class AskAnswerPlan(
    val body: String,
    val postBases: Boolean,
    val bases: List<String>,
)

internal fun planAskAnswer(
    topic: String,
    directRead: Boolean,
    bibleBlock: String,
    thematicHitCount: Int,
    contentHitCount: Int,
    missingDetail: String,
    contentLines: List<String>,
    missingBases: List<String>,
    simplify: Boolean,
): AskAnswerPlan {
    val readSatisfied = directRead && bibleBlock.isNotBlank()
    return AskAnswerPlan(
        body = answerAskBody(
            topic = topic,
            thematicHitCount = thematicHitCount,
            contentHitCount = contentHitCount,
            bibleBlock = bibleBlock,
            missingDetail = missingDetail,
            contentLines = contentLines,
            simplify = simplify,
            directRead = directRead,
        ),
        postBases = missingBases.isNotEmpty() && !readSatisfied,
        bases = missingBases,
    )
}

/**
 * T2 (chat minimalista): banner de setup só quando o setup está
 * incompleto (sem vínculos), não dispensado e antes do primeiro uso.
 * Após o 1º envio, nunca mais. Puro/testável.
 */
fun shouldShowSetupBanner(
    isSetupComplete: Boolean,
    dismissed: Boolean,
    seen: Boolean,
): Boolean = !isSetupComplete && !dismissed && !seen

/**
 * T2 — aviso não bloqueante de fidelidade oratória. `null` quando ok.
 * Consome o verificador existente
 * [com.bettertalker.app.data.copilot.OratoryFidelityCheck]. Puro/testável.
 */
fun fidelityRevisionNotice(
    report: com.bettertalker.app.data.copilot.OratoryFidelityCheck.Report
): String? {
    if (report.ok) return null
    val parts = buildList {
        if (report.inventedReferences.isNotEmpty()) {
            add("referências sem apoio: " + report.inventedReferences.joinToString(", "))
        }
        if (report.leakedReferences.isNotEmpty()) {
            add("referências de outro ponto: " + report.leakedReferences.joinToString(", "))
        }
        if (report.unsupportedNumbers.isNotEmpty()) {
            add("números sem apoio: " + report.unsupportedNumbers.joinToString(", "))
        }
    }
    return "⚠️ Revise: " + parts.joinToString("; ")
}

/**
 * T4 (Mini Discurso): texto pronto para inserir no editor — remove as tags
 * `〈sugestão〉…〈/sugestão〉` (marcador interno do verificador, nunca conteúdo)
 * e apara. Puro/testável.
 */
internal fun cleanForInsert(raw: String): String {
    // #8c: limpeza DEFAULT em toda inserção — tags internas, preâmbulo/
    // pós-escrito "meta" e linhas em branco duplicadas.
    val stripped = stripMetaPreamble(stripPromptTags(raw))
    return stripped.replace(Regex("\\n{3,}"), "\n\n").trim()
}

/**
 * Texto do card (`<texto-do-card>`) → HTML do editor.
 *
 * O card pode vir como texto puro, markdown (`**negrito**`) ou HTML
 * (`<p><b>Papel:</b>…`). O caminho card-first gravava o texto cru dentro de
 * `<p>`, então os marcadores apareciam literais no editor. Normaliza para
 * markdown (remove `〈sugestão〉` e converte HTML inline) e usa o MESMO
 * parser do `insertMarkdown` para gerar o HTML final. Puro/testável.
 */
internal fun cardTextToEditorHtml(text: String): String {
    val markdown = HtmlInlineSanitizer.htmlInlineToMarkdown(stripInternalTags(text))
    if (markdown.isBlank()) return ""
    return com.mohamedrejeb.richeditor.model.RichTextState()
        .apply { setMarkdown(markdown) }
        .toHtml()
}

/**
 * #17-fix: modo de pensamento do chip (per-session, default Rápido).
 * FAST = "low" · DEEP = "high" — rotas estruturadas ignoram (ver
 * [thinkingEffortFor] e DeepSeekProvider.reasoningEffortFor).
 */
enum class ThinkingMode {
    FAST, DEEP;

    /** #17-fix: alternância pura (testável). */
    fun toggled(): ThinkingMode = if (this == FAST) DEEP else FAST

    companion object {
        val DEFAULT = FAST
    }
}

/** #17-fix: esforço de reasoning do chip para as rotas criativas. Puro. */
fun thinkingEffortFor(mode: ThinkingMode): String =
    if (mode == ThinkingMode.DEEP) com.bettertalker.app.data.llm.DeepSeekProvider.REASONING_EFFORT_DEEP
    else com.bettertalker.app.data.llm.DeepSeekProvider.REASONING_EFFORT

/**
 * #8c (GAP-4): dica discreta de ação quando a resposta fecha decisões —
 * usa o comando de inserção que já existe ("insira isso").
 */
internal const val INSERT_INSTRUCTION =
    "_Se estiver de acordo, diga \"insira isso\" para eu colocar no card._"

/**
 * #8c (GAP-4): anexa a instrução discreta quando a resposta tem decisões
 * (〈decisão〉 ou pista explícita). Idempotente — nunca duplica. Puro/testável.
 */
internal fun appendInsertInstruction(finalText: String, responseText: String): String {
    if (com.bettertalker.app.data.copilot.extractDecisions(responseText).isEmpty()) return finalText
    if (finalText.contains(INSERT_INSTRUCTION)) return finalText
    return finalText.trimEnd() + "\n\n" + INSERT_INSTRUCTION
}

/**
 * #15a: aviso suave quando a resposta é gerada SEM S-34 vinculado — o gate
 * duro ("Importe o S-34") foi removido; isto só informa. Nunca bloqueia.
 *
 * exp/mentoria-e-verifier (2026-10-21): o texto antigo ("o texto pode não
 * seguir a estrutura original") era FALSO para a nota colada — a estrutura
 * do esboço está no dossiê ("## ESTRUTURA DO DISCURSO", "## SEÇÃO ATUAL",
 * "## LINHA DE RACIOCÍNIO") e foi usada de verdade (A/B 2026-10-21: o app
 * identificou os 3 movimentos e as refs). Agora o aviso diz o que aconteceu.
 */
internal const val NO_S34_WARNING =
    "_⚠️ O arquivo S-34 não está vinculado — usei a estrutura do seu esboço na nota._"

/** #15a: anexa o aviso suave ao fim da resposta. Idempotente — nunca duplica. Puro/testável. */
internal fun appendNoS34Warning(finalText: String): String {
    if (finalText.contains(NO_S34_WARNING)) return finalText
    val base = finalText.trimEnd()
    return if (base.isEmpty()) NO_S34_WARNING else base + "\n\n" + NO_S34_WARNING
}

/** T4: confirmação de inserção no tópico em foco (ou na nota, sem alvo). */
internal fun insertConfirmation(topic: String?): String =
    if (topic != null) "Inserido no tópico “$topic”." else "Inserido na nota."

/**
 * #24-fix — remove `</texto-do-card>` órfão (sem abridor) do texto postado
 * no chat. Com abridor, o parser do #21 converte o bloco — intacto; sem,
 * o fechamento é ruído (render/TTS). Linhas vazias duplicadas que sobrarem
 * são colapsadas. Puro/testável.
 */
internal fun stripOrphanCardClose(raw: String): String =
    if (raw.contains(com.bettertalker.app.ui.components.TEXT_FOR_CARD_OPEN)) {
        raw
    } else {
        raw.replace(com.bettertalker.app.ui.components.TEXT_FOR_CARD_CLOSE, "")
            .replace(Regex("\\n{3,}"), "\n\n")
    }

/**
 * #15d — query do RAG enriquecida: título da seção em foco + título da
 * nota + títulos das seções do S-34 (resumo, quando houver) + prosa do
 * bloco + pergunta. Sem contexto, mantém o comportamento antigo
 * (`blockText + " " + question`). Teto 2500 — o fallback adaptativo
 * cobre o caso em que a query enriquecida ainda é fraca. Pura/testável.
 */
internal fun enrichedRetrievalQuery(
    blockText: String,
    question: String,
    sectionTitle: String? = null,
    noteTitle: String? = null,
    s34SectionTitles: List<String> = emptyList(),
    /** v2.7.3: refs citadas no esboço (w25.07 §8, it "Gedalias"…) na query. */
    citedRefs: List<String> = emptyList(),
    max: Int = 2500,
): String {
    val context = buildString {
        if (!sectionTitle.isNullOrBlank()) append(sectionTitle.trim())
        if (!noteTitle.isNullOrBlank()) {
            if (isNotEmpty()) append(" · ")
            append(noteTitle.trim())
        }
        s34SectionTitles.forEach { t ->
            if (t.isNotBlank()) {
                if (isNotEmpty()) append(" · ")
                append(t.trim())
            }
        }
        citedRefs.filter { it.isNotBlank() }.take(12).forEach { r ->
            if (isNotEmpty()) append(" · ")
            append(r.trim())
        }
    }
    val base = if (context.isEmpty()) "$blockText $question" else "$context $blockText $question"
    return base.take(max)
}

/**
 * #26-fix-c — histórico do reenvio (Regenerar/Retry): remove da continuidade
 * a pergunta atual (último turno do usuário), que vira o "texto atual" do
 * prompt. Puro/testável.
 */
internal fun historyForResend(turns: List<ChatTurn>): List<ChatTurn> =
    if (turns.lastOrNull()?.fromMe == true) turns.dropLast(1) else turns

/** #ui-polish: instrução do "Continuar gerando" (append na mesma bolha). */
const val CONTINUE_INSTRUCTION =
    "Continue exatamente de onde a resposta anterior parou. Não repita nada do que já foi dito, " +
        "não recomece e mantenha o mesmo tom, formato e nível de detalhe."

/**
 * #ui-polish: texto final do "Continuar" — remove o marcador de corte
 * (" [...]") do trecho antigo e anexa a continuação como parágrafo novo.
 * Puro/testável.
 */
internal fun mergeContinuation(existing: String, continuation: String): String {
    val base = existing.removeSuffix(" [...]").trimEnd()
    val extra = continuation.trim()
    return when {
        base.isEmpty() -> extra
        extra.isEmpty() -> existing
        else -> base + "\n\n" + extra
    }
}

/**
 * T5 (Mini Discurso) — destino de uma ideia no editor: tópico (`sectionId`)
 * ou âncora de heading (notas legadas, sem seções). Puro.
 */
data class InsertDestination(
    val label: String,
    val sectionId: String? = null,
    val heading: String? = null,
)

/**
 * T5 — destinos de inserção a partir das seções: só tópicos (BODY), na
 * ordem da nota, com a duração planejada. Puro/testável.
 */
internal fun topicDestinations(sections: List<SpeechSectionEntity>): List<InsertDestination> =
    sections.filter { it.role == SectionRole.BODY.name }
        .sortedBy { it.order }
        .map { InsertDestination(label = "${it.title} · ${it.minutes} min", sectionId = it.id) }

/** T5 — tópicos primeiro; sem tópicos, cai nos headings legados (notas antigas). */
internal fun insertionDestinations(
    topics: List<InsertDestination>,
    legacyHeadings: List<String>,
): List<InsertDestination> =
    if (topics.isNotEmpty()) topics
    else legacyHeadings.map { InsertDestination(label = it, heading = it) }

/** Tópico do draft em edição (mesmo formato persistido nas mensagens). */
typealias DraftSection = ChatCodec.DraftItem

class CopilotViewModel(
    ctx: android.content.Context,
    private val db: AppDatabase,
    private val noteId: String? = null,
    private val voiceEngine: com.bettertalker.app.data.voice.VoiceEngine? = null,
    /** BETA-TESTABILITY/P10 — seam de provider; default = produção. */
    private val providerSource: ProviderSource = DefaultProviderSource,
) : ViewModel() {
    private val app = ctx.applicationContext
    private val repo = CopilotRepository(db)
    private val outlines = OutlineRepository(app, db)
    /** Cache do inventário de fontes para o diagnóstico do Mentor. */
    private var diagnosisSourcesCache: Pair<String, NoteSources>? = null
    private val diagnosisSourcesMutex = Mutex()
    private val transactionRunner = RoomTransactionRunner(db)
    // 1C.2.1B1/1C.2.2A: ledger de decisões e reconciliação de seções.
    private val decisionMemory = DecisionMemoryRepository(db.decisionDao(), transactionRunner)
    // 3.2.3c: persistência do esboço convertido (seções + sub-pontos).
    private val outlineImportService = OutlineImportService(
        transactionRunner = transactionRunner,
        sectionDao = db.speechSectionDao(),
        subPointDao = db.subPointDao(),
        tombstoneDao = db.tombstoneDao(),
        decisionReconciliation = decisionMemory.asReconciliationHook(),
    )
    // 1C.2.1B1: captura do aceite estrutural, na mesma transação do aceite.
    private val structureAcceptService = StructureAcceptService(
        transactionRunner = transactionRunner,
        sectionDao = db.speechSectionDao(),
        decisionMemory = decisionMemory,
    )
    private val decisionSupersessionService = DecisionSupersessionService(decisionMemory)
    private val decisionSupersessionSession = DecisionSupersessionSession()
    private val structureAcceptInFlight = AtomicBoolean(false)
    private val decisionSupersessionInFlight = AtomicBoolean(false)
    private val _decisionSupersessionPrompt =
        MutableStateFlow<DecisionSupersessionPrompt?>(null)
    val decisionSupersessionPrompt: StateFlow<DecisionSupersessionPrompt?> =
        _decisionSupersessionPrompt.asStateFlow()
    // 1C.2.2A: visão somente leitura da memória persistida da nota.
    private val _decisionMemoryUi = MutableStateFlow(DecisionMemoryUiState())
    val decisionMemoryUi: StateFlow<DecisionMemoryUiState> =
        _decisionMemoryUi.asStateFlow()
    // 1C.2.2B1a — feedback efêmero para ações na Memória do Mentor.
    private val _decisionMemoryNotice = MutableStateFlow<String?>(null)
    val decisionMemoryNotice: StateFlow<String?> = _decisionMemoryNotice.asStateFlow()
    fun consumeDecisionMemoryNotice() { _decisionMemoryNotice.value = null }
    private val settings = SettingsStore(app)
    private val notes = NotesRepository(app, db)
    private val _query = MutableStateFlow("")
    private val _busy = MutableStateFlow(false)
    private val _summary = MutableStateFlow("")
    private val _ideas = MutableStateFlow<List<IdeaCard>>(emptyList())
    private val _sectionBusy = MutableStateFlow<String?>(null)
    private val _insert = MutableStateFlow<InsertRequest?>(null)
    private val _missing = MutableStateFlow<List<BasePub>>(emptyList())
    private val _refsBusy = MutableStateFlow(false)
    private val _refs = MutableStateFlow<List<RefDetector.RefStatus>?>(null)
    val query = _query.asStateFlow()
    val busy = _busy.asStateFlow()
    val summary = _summary.asStateFlow()
    val ideas = _ideas.asStateFlow()
    val sectionBusy = _sectionBusy.asStateFlow()
    val insertReq = _insert.asStateFlow()
    val missing = _missing.asStateFlow()
    val refsBusy = _refsBusy.asStateFlow()
    val refs = _refs.asStateFlow()

    // ---------- esboço ----------
    private val _outlineInfo = MutableStateFlow<OutlineEntity?>(null)
    val outlineInfo = _outlineInfo.asStateFlow()
    val outlineSections = MutableStateFlow<List<OutlineSection>>(emptyList())

    // prévia de importação/cola (editável antes de vincular)
    private val _draftName = MutableStateFlow("")
    private val _draftTitle = MutableStateFlow("")
    private val _draftTotal = MutableStateFlow<Int?>(null)
    private val _draftPreamble = MutableStateFlow("")
    private val _draft = MutableStateFlow<List<DraftSection>>(emptyList())
    private val _dropped = MutableStateFlow(0)
    private val _merges = MutableStateFlow<List<PastedOutlineAnalyzer.MergeSuggestion>>(emptyList())
    /** pares dispensados (chave estável) para não ressugerir */
    private val dismissedMerges = mutableSetOf<String>()
    private val _candTexts = MutableStateFlow<List<String>>(emptyList())
    private val _previewRefsJson = MutableStateFlow("[]")
    private val _outlineRefs = MutableStateFlow<List<RefDetector.RefStatus>?>(null)
    private val _dlError = MutableStateFlow("")
    private val _importNotice = MutableStateFlow<String?>(null)
    val outlineRefs = _outlineRefs.asStateFlow()
    val dlError = _dlError.asStateFlow()
    val importNotice = _importNotice.asStateFlow()
    val draftName = _draftName.asStateFlow()
    val draftTitle = _draftTitle.asStateFlow()
    val draftTotal = _draftTotal.asStateFlow()
    val draftPreamble = _draftPreamble.asStateFlow()
    val draft = _draft.asStateFlow()
    val dropped = _dropped.asStateFlow()
    val merges = _merges.asStateFlow()

    init {
        refreshBases()
        if (noteId != null) {
            viewModelScope.launch {
                db.noteDao().observeById(noteId).collect { n ->
                    if (n != null) {
                        _noteText.value = (n.title + "\n" + n.mdText)
                        _noteTitle.value = n.title
                        // Corpo puro (sem título): foco de proposta/aceite. O título
                        // vive em campo separado e nunca está no richHtml — se o
                        // foco incluísse o título, o stale nunca bateria (§23).
                        _noteBody.value = n.mdText
                        // título da nota é mestre: propaga ao esboço vinculado
                        val o = outlines.get(noteId)
                        if (o != null && n.title.isNotBlank() && o.title != n.title) {
                            outlines.updateTitle(noteId, n.title)
                        }
                        suggestSyncIfEdited(n.mdText)
                    }
                }
            }
            viewModelScope.launch {
                outlines.observe(noteId).collect { list ->
                    val o = list.firstOrNull()
                    _outlineInfo.value = o
                    outlineSections.value =
                        if (o != null) OutlineParser.fromJson(o.sectionsJson) else emptyList()
                    refreshOutlineRefs()
                    prefetchDiagnosisSources()
                }
            }
            viewModelScope.launch {
                // espera a primeira leitura do banco para limpar prévias
                // de draft órfãs (processo morreu no meio da edição).
                // T1 (chat minimalista): sem balão de boas-vindas — o chat
                // abre vazio, direto na conversa.
                kotlinx.coroutines.flow.combine(
                    db.noteDao().observeById(noteId),
                    outlines.observe(noteId)
                ) { n, _ -> n }.first()
                // limpa prévias de draft órfãs (processo morreu no meio da edição)
                try {
                    db.chatDao().all(noteId).filter { it.kind == "draft" }
                        .forEach { db.chatDao().delete(it.id) }
                } catch (_: Exception) {
                }
                prefetchDiagnosisSources()
                cleanupPendingQualityReviews(noteId)
            }
        }
        // Fonte única reativa: download/indexação/reindexação mudam o status
        // do checklist. O chat reavalia o card do gate e o card do ponto sem
        // precisar fechar/reabrir a tela.
        viewModelScope.launch {
            db.attachmentDao().observe().collectLatest {
                delay(500)
                onAttachmentsChanged()
            }
        }
    }

    private suspend fun onAttachmentsChanged() {
        refreshBases()
        if (pendingSourceGate != null) {
            refreshSourcesNeededInternal()
        }
        if (_focusSources.value != null) {
            reanalyzeFocusSourcesNow()
        }
        prefetchDiagnosisSources()
    }

    fun setQuery(v: String) { _query.value = v }
    fun consumeInsert() {
        _insert.value = null
        pumpInserts()
    }

    /**
     * Sugere sincronizar quando os títulos vinculados somem da nota.
     * Só sugere (nunca escreve); uma vez por mudança nos títulos.
     */
    private suspend fun suggestSyncIfEdited(mdText: String) {
        val linked = outlineSections.value.map { it.title }
        if (linked.isEmpty() || _draft.value.isNotEmpty()) return
        val heads = com.bettertalker.app.data.util.headingsOf(mdText)
        // sem títulos na nota (esqueleto ainda a caminho): nada a sugerir
        if (heads.isEmpty()) return
        val norm = { s: String -> com.bettertalker.app.data.util.normalizeText(s) }
        val mismatch = linked.any { l -> heads.none { norm(it) == norm(l) } }
        if (!mismatch) return
        val key = heads.joinToString("|")
        if (key == syncSuggestKey) return
        syncSuggestKey = key
        post(false, "text", ChatCodec.escMap(mapOf(
            "text" to "Vi que você editou os tópicos na nota. Diga “sincronizar” para atualizar o esboço.")))
    }

    fun refreshBases() = viewModelScope.launch {
        val slots = repo.missingBases().toSet()
        _missing.value = BASE_PUBS.filter { slots.contains(it.slot) }
    }

    private suspend fun needOutline(): Boolean {
        if (noteId == null) return true
        return !repo.hasOutline(noteId)
    }

    fun summarize() = viewModelScope.launch {
        if (needOutline()) {
            _summary.value = ""
            return@launch
        }
        _busy.value = true
        val hits = repo.askScoped(_query.value.ifBlank { "discurso" }, noteId)
        _summary.value = repo.summary(hits)
        _busy.value = false
    }

    fun ideas() = viewModelScope.launch {
        if (needOutline()) return@launch
        _busy.value = true
        val topic = _query.value.ifBlank { "discurso" }
        val hits = repo.askScoped(topic, noteId)
        // genéricas entram em grupo próprio, sem apagar as por seção
        val generic = repo.ideasFor(topic, hits).map { it.copy(sectionTitle = "") }
        _ideas.value = _ideas.value.filter { it.sectionTitle.isNotEmpty() } + generic
        _busy.value = false
    }

    /** Gera ideias para UMA seção (avulsa), substituindo as dela na lista. */
    fun generateForSection(
        section: OutlineSection,
        neighbors: List<String>,
        subtopics: List<String> = emptyList()
    ) = viewModelScope.launch {
        _sectionBusy.value = section.title
        try {
            val scope = refScope()
            postSectionRefs(section)
            val cards = repo.ideasForSection(section, neighbors, _query.value, noteId,
                scope.keys.toList(), scope, subtopics)
            _ideas.value = _ideas.value.filter { it.sectionTitle != section.title } + cards
            if (cards.isNotEmpty()) {
                lastSection = section.title
                pendingAsk = null
                post(false, "ideas", ChatCodec.escMap(mapOf(
                    "section" to section.title,
                    "cards" to ChatCodec.cardsToJson(cards))))
            }
        } finally {
            _sectionBusy.value = null
        }
    }

    /** Atalho da conversa: gera para a seção pelo título (botão Gerar). */
    fun generateForSectionTitle(title: String) = viewModelScope.launch {
        val secs = outlineSections.value
        val idx = secs.indexOfFirst { it.title == title }
        if (idx < 0) {
            postText("Essa seção não existe mais no esboço.")
            return@launch
        }
        val s = secs[idx]
        generateForSection(s, listOfNotNull(
            secs.getOrNull(idx - 1)?.title, secs.getOrNull(idx + 1)?.title),
            childTitles(secs, idx))
    }

    fun dismissIdea(card: IdeaCard) {
        _ideas.value = _ideas.value.filter { it !== card }
    }

    fun insert(card: IdeaCard, editedBody: String, dest: InsertDestination?) {
        val body = cleanForInsert(editedBody.ifBlank { card.body })
        insertedTitles += com.bettertalker.app.data.util.normalizeText(card.title)
        pendingInserts += InsertRequest(
            "## ${card.title}\n\n$body\n\n> ${card.snippet}" +
                (if (card.source.isNotEmpty()) "\n> Fonte: ${card.source}" else ""),
            dest?.heading ?: card.sectionTitle.ifEmpty { null },
            targetSectionId = dest?.sectionId,
        )
        pumpInserts()
    }

    /** Fila de inserções: o slot único (_insert) perdia pedidos em rajada. */
    private val pendingInserts = ArrayDeque<InsertRequest>()

    /**
     * F2.3: manda um texto do chat para o tópico em foco. Entra na MESMA
     * fila de inserção do editor — o roteamento (tópico vs. legado) fica
     * no `queueInsertForTarget`.
     */
    fun insertTextIntoScope(text: String, heading: String? = null) {
        // T4: as tags 〈sugestão〉 são marcador interno — nunca vão para o editor.
        val clean = cleanForInsert(text)
        if (clean.isBlank()) return
        pendingInserts += InsertRequest(clean, heading)
        pumpInserts()
    }

    private fun pumpInserts() {
        if (_insert.value == null) _insert.value = pendingInserts.removeFirstOrNull()
    }

    // ---------- card-first fase 1: insert/replace/undo ----------

    /** Insere o card ao final do alvo (primário). */
    fun appendCard(messageId: String) = viewModelScope.launch {
        applyCard(messageId, CardInsertMode.APPEND)
    }

    /** Substitui o alvo; a confirmação é da UI. */
    fun replaceCard(messageId: String) = viewModelScope.launch {
        applyCard(messageId, CardInsertMode.REPLACE)
    }

    /** FAILED (insert/undo): repete a MESMA ação que falhou. */
    fun retryCard(messageId: String) = viewModelScope.launch {
        val nid = noteId ?: return@launch
        val entity = db.chatDao().all(nid).firstOrNull { it.id == messageId } ?: return@launch
        val map = ChatCodec.unescMap(entity.payload)
        val card = CardPayload.fromMap(map) ?: return@launch
        if (card.status != CardStatus.FAILED) return@launch
        when (cardRetry[messageId]) {
            CardRetry.UNDO -> undoCardNow(messageId)
            CardRetry.INSERT, null -> {
                cardRetry[messageId] = CardRetry.INSERT
                updateCardPayload(messageId, map, card.copy(status = CardStatus.AVAILABLE))
                applyCard(messageId, CardInsertMode.APPEND)
            }
        }
    }

    fun dismissCard(messageId: String) = viewModelScope.launch {
        dismissCardNow(messageId, reason = "USER")
    }

    private suspend fun dismissCardNow(messageId: String, reason: String = "USER") {
        val nid = noteId ?: return
        val entity = db.chatDao().all(nid).firstOrNull { it.id == messageId } ?: return
        val map = ChatCodec.unescMap(entity.payload)
        val card = CardPayload.fromMap(map) ?: return
        cardRetry.remove(messageId)
        updateCardPayload(messageId, map, card.copy(status = CardStatus.DISMISSED))
        logCard(messageId, "DISMISS", card, 0)
        CardMetrics.dismissed(reason)
    }

    /**
     * “Transformar em card”: a seleção vira o texto do card, sem chamar o
     * LLM e sem alterar a nota. O alvo/hash são capturados AGORA; a revisão
     * (editar/inserir/dispensar) é a mesma dos cards gerados.
     */
    fun transformSelectionToCard() = viewModelScope.launch {
        if (_chatBusy.value) {
            _cardEvents.tryEmit(CardUiEvent("Aguarde a geração atual terminar."))
            return@launch
        }
        val selected = lastEditorSelection
        val text = (selected?.text ?: _selection.value).trim()
        if (text.isBlank()) {
            _cardEvents.tryEmit(
                CardUiEvent("Selecione um texto no editor para transformar em card."),
            )
            return@launch
        }
        val target = captureTransformTarget(
            sectionIdHint = selected?.sectionId,
            subPointIdHint = selected?.subPointId,
        )
        // A revisão precisa acontecer no MESMO tópico do alvo.
        val targetScope = selected?.sectionId ?: target?.id
        if (selected != null) {
            _chatScope.value = selected.sectionId
            _focusMode.value = FocusMode.SECTION
        }
        postTransformCard(text, target, targetScope)
        lastEditorSelection = null
        _canTransformSelection.value = false
    }

    /**
     * Transformação disparada DENTRO do editor (a seleção não se perde ao
     * navegar). Captura a seção agora e já abre a revisão no chat.
     */
    fun transformSelectionToCardFrom(sectionId: String, text: String) =
        viewModelScope.launch {
            if (_chatBusy.value) {
                _cardEvents.tryEmit(CardUiEvent("Aguarde a geração atual terminar."))
                return@launch
            }
            val clean = text.trim().take(MAX_SELECTION_CHARS)
            if (clean.isBlank()) return@launch
            val target = captureTransformTarget(sectionIdHint = sectionId)
            _chatScope.value = sectionId
            _focusMode.value = FocusMode.SECTION
            postTransformCard(clean, target, sectionId)
            lastEditorSelection = null
            _canTransformSelection.value = false
        }

    private suspend fun postTransformCard(
        text: String,
        target: CardTarget?,
        targetScope: String?,
    ) {
        val previous = activeCardTarget
        activeCardTarget = target
        try {
            post(
                fromMe = false,
                kind = "text",
                payload = ChatCodec.escMap(
                    mapOf("text" to "<texto-do-card>$text</texto-do-card>"),
                ),
                targetScope = targetScope,
                cardOrigin = CardOrigin.TRANSFORM,
            )
            CardMetrics.transform(
                target = target?.kind?.name ?: "NO_TARGET",
                source = target?.capturedFrom?.name,
                chars = text.length,
            )
            _cardEvents.tryEmit(
                CardUiEvent("Card criado a partir da seleção. Revise antes de inserir."),
            )
        } finally {
            activeCardTarget = previous
        }
    }

    private suspend fun captureTransformTarget(
        sectionIdHint: String? = null,
        subPointIdHint: String? = null,
    ): CardTarget? {
        val nid = noteId ?: return null
        val now = System.currentTimeMillis()
        val sectionId = sectionIdHint
            ?: _chatScope.value
            ?: _pushedContext?.sectionId
        if (sectionId == null) {
            if (_focusMode.value == FocusMode.WHOLE) {
                val note = db.noteDao().get(nid) ?: return null
                return cardTargetForNote(
                    noteId = nid,
                    label = note.title,
                    richHtml = note.richHtml,
                    capturedFrom = CardCapturedFrom.TRANSFORM,
                    capturedAt = now,
                )
            }
            return null
        }
        val section = db.speechSectionDao().get(sectionId) ?: return null
        val focus = subPointIdHint?.let { id ->
            db.subPointDao().get(id)?.let { "Ponto ${it.order + 1}" }
        }
        return cardTargetForSection(
            sectionId = sectionId,
            label = section.title,
            contentHtml = section.contentHtml,
            capturedFrom = CardCapturedFrom.TRANSFORM,
            capturedAt = now,
            focusLabel = focus,
        )
    }

    /** Revisão do card: troca só o bloco do card, preservando a conversa. */
    fun updateCardText(messageId: String, newText: String) = viewModelScope.launch {
        val clean = newText.trim().take(20_000)
        if (clean.isBlank()) return@launch
        val nid = noteId ?: return@launch
        val entity = db.chatDao().all(nid).firstOrNull { it.id == messageId } ?: return@launch
        val map = ChatCodec.unescMap(entity.payload)
        val card = CardPayload.fromMap(map) ?: return@launch
        if (card.status == CardStatus.APPLIED ||
            card.status == CardStatus.DISMISSED ||
            card.status == CardStatus.FAILED
        ) {
            return@launch
        }
        val updated = replaceCardTextBlock(map["text"].orEmpty(), clean) ?: return@launch
        val newMap = map.toMutableMap().apply {
            put("text", updated)
            put("cardSummary", capCardSummary(clean))
            // Conteúdo alterado invalida a aprovação anterior; o gate rejeita
            // até haver nova proveniência verificável.
            remove(DeliveryProvenance.KEY)
            remove(DeliveryProvenance.KEY_SHA256)
        }
        deliveryProvenance.remove(messageId)
        db.chatDao().updateMessagePayload(messageId, ChatCodec.escMap(newMap))
    }

    /**
     * BETA-TRUST/P1 — texto liberado para histórico/cópia/editor. Nenhuma rota
     * deve copiar o payload cru: a decisão é central e always-on.
     */
    /**
     * BETA-TRUST/P2 — histórico/cópia usam a proveniência do próprio turno.
     * Sem vínculo vigente (restart, troca de nota/seção), falha fechada: o
     * texto permanece no registro, mas não é copiado nem reinserido.
     */
    /** P10.2 — vínculo utilizável: cancelada nunca é conteúdo final. */
    private fun eligibleBound(messageId: String, text: String): DeliveryProvenance? {
        val payload = messagePayloads[messageId] ?: return null
        val bound = provenanceForMessage(deliveryProvenance, messageId, noteId)
            ?: return null
        if (!bound.usableForFinalUse(payload)) return null
        if (payload.contentForProvenance() != text) return null
        return bound.takeIf { it.authorizesMessage(noteId, text, turnScope ?: _chatScope.value) }
    }

    fun eligibleTextForUse(
        messageId: String,
        text: String,
        fromMe: Boolean = false,
    ): String {
        if (fromMe) return text
        val bound = eligibleBound(messageId, text) ?: return ""
        val decision = ContentEligibilityGate.forHistory(
            text, bound.corpus, bound.questionRefs,
        )
        return if (decision.allowed) decision.text else ""
    }

    /** P3/P4 — rota real de inserção usa `forTopicInsert`, não `forHistory`. */
    fun insertEligibleTextIntoScope(messageId: String, text: String) {
        val bound = eligibleBound(messageId, text) ?: return
        val decision = ContentEligibilityGate.forTopicInsert(
            text, bound.corpus, bound.questionRefs,
        )
        if (decision.allowed && decision.text.isNotBlank()) {
            insertTextIntoScope(decision.text)
        }
    }

    /** P10.2 — recorte da última resposta: mantém o vínculo, mas não exige
     * hash do texto integral (o recorte é, por definição, um subconjunto). */
    fun insertEligibleSnippetIntoScope(messageId: String, snippet: String) {
        val payload = messagePayloads[messageId] ?: return
        val bound = provenanceForMessage(deliveryProvenance, messageId, noteId) ?: return
        if (!bound.usableForFinalUse(payload)) return
        val decision = ContentEligibilityGate.forTopicInsert(
            snippet, bound.corpus, bound.questionRefs,
        )
        if (decision.allowed && decision.text.isNotBlank()) {
            insertTextIntoScope(decision.text)
        }
    }

    /** P3 — registro antigo permanece no banco; a exibição é marcada. */
    fun historyTextFor(messageId: String, raw: String, fromMe: Boolean): String {
        if (fromMe) return raw
        val safe = eligibleTextForUse(messageId, raw)
        return safe.ifBlank { "[conteúdo histórico sem fonte verificável]" }
    }

    /** BETA-TRUST/P2 — cópia usa o vínculo persistido, não o turno vivo. */
    fun eligibleCopyText(
        messageId: String,
        text: String,
        fromMe: Boolean = false,
    ): String {
        if (fromMe) return text
        val bound = eligibleBound(messageId, text) ?: return ""
        val decision = ContentEligibilityGate.forResponseCopy(
            text, bound.corpus, bound.questionRefs,
        )
        return if (decision.allowed) decision.text else ""
    }

    /** BETA-TRUST/P2 — cópia de card usa a entrada específica da rota. */
    fun eligibleCardCopyText(messageId: String, text: String): String {
        val bound = eligibleBound(messageId, text) ?: return ""
        val decision = ContentEligibilityGate.forCardCopy(text, bound.corpus, bound.questionRefs)
        return if (decision.allowed) decision.text else ""
    }

    /**
     * BETA-TRUST/P2 — contrato de handoff para C/AI-09: lê a proveniência
     * persistida da mensagem/card original. O chamador deve usar
     * [DeliveryProvenance.rewriteFrom] e passar `provenanceSource` ao `post`;
     * o texto revisado nunca é usado como corpus.
     */
    suspend fun deliveryProvenanceFor(messageId: String): DeliveryProvenance? {
        val entity = db.chatDao().get(messageId) ?: return null
        val map = ChatCodec.unescMap(entity.payload)
        if (map.isCancelledTurn()) return null
        return DeliveryProvenance.fromPayload(map)
            ?.takeIf { it.messageId == messageId }
    }

    /** Verificação warn-only: informa, nunca remove texto nem bloqueia insert. */
    fun verifyCard(messageId: String) = viewModelScope.launch {
        if (messageId in _cardVerifying.value) return@launch
        val nid = noteId ?: return@launch
        val map = db.chatDao().all(nid).firstOrNull { it.id == messageId }
            ?.let { ChatCodec.unescMap(it.payload) } ?: return@launch
        val card = CardPayload.fromMap(map) ?: return@launch
        val text = extractCardText(map["text"].orEmpty()) ?: return@launch
        _cardVerifying.value = _cardVerifying.value + messageId
        try {
            val v = verifyText(
                text,
                blockId = null,
                scopeKey = nid,
                retrieve = ::verifyRetrieve,
            )
            _cardVerifications.value = _cardVerifications.value + (messageId to v)
            _cardVerificationNotices.value = _cardVerificationNotices.value - messageId
            logCard(messageId, "VERIFY", card, text.length)
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            _cardVerificationNotices.value = _cardVerificationNotices.value +
                (messageId to "Não foi possível verificar agora (acervo indisponível).")
        } finally {
            _cardVerifying.value = _cardVerifying.value - messageId
        }
    }

    /** NO_TARGET: escolhe a seção e captura o hash NAQUELE momento. */
    fun pickCardTarget(messageId: String, sectionId: String) = viewModelScope.launch {
        val nid = noteId ?: return@launch
        val section = db.speechSectionDao().get(sectionId)
            ?.takeIf { it.noteId == nid }
            ?: return@launch // alvo de outra nota nunca é aceito
        val entity = db.chatDao().all(nid).firstOrNull { it.id == messageId } ?: return@launch
        val map = ChatCodec.unescMap(entity.payload)
        val card = CardPayload.fromMap(map) ?: return@launch
        val picked = applyUserPick(
            card = card,
            sectionId = section.id,
            label = section.title,
            contentHtml = section.contentHtml,
            now = System.currentTimeMillis(),
        )
        val rebased = map.toMutableMap()
        DeliveryProvenance.fromPayload(map)
            ?.takeIf { it.messageId == messageId }
            ?.let { bound ->
                val updated = bound.withTargetKey(cardTargetKey(picked), authorized = true)
                    ?: return@let
                rebased.putAll(updated.toPayload())
                deliveryProvenance[messageId] = updated
            }
        updateCardPayload(messageId, rebased, picked)
        logCard(messageId, "USER_PICK", picked, 0)
        CardMetrics.target(
            kind = "NO_TARGET",
            picked = "USER_PICK",
            target = picked.targetKind?.name,
        )
    }

    fun undoCard(messageId: String) = viewModelScope.launch {
        undoCardNow(messageId)
    }

    private suspend fun undoCardNow(messageId: String) {
        val nid = noteId ?: return
        val entity = db.chatDao().all(nid).firstOrNull { it.id == messageId } ?: return
        val map = ChatCodec.unescMap(entity.payload)
        val card = CardPayload.fromMap(map) ?: return
        val snapshot = cardUndo[messageId]
        if (snapshot == null) {
            _cardEvents.tryEmit(
                CardUiEvent("Sessão encerrada: não é possível desfazer esta inserção."),
            )
            return
        }
        val now = System.currentTimeMillis()
        val currentHash = when (snapshot.targetKind) {
            CardTargetKind.SECTION -> db.speechSectionDao().get(snapshot.targetId)
                ?.let { hashText(it.contentHtml) }
            CardTargetKind.NOTE -> db.noteDao().get(snapshot.targetId)
                ?.let { hashText(it.richHtml) }
        }
        if (currentHash != snapshot.postHash) {
            updateCardPayload(messageId, map, card.copy(status = CardStatus.STALE))
            _cardEvents.tryEmit(
                CardUiEvent("O texto mudou depois da inserção; não é possível desfazer."),
            )
            return
        }
        try {
            // Undo atômico: o texto do alvo e o status do card (AVAILABLE)
            // commitam juntos; se o status falhar, o texto NÃO é restaurado
            // pela metade.
            when (snapshot.targetKind) {
                CardTargetKind.SECTION -> {
                    val section = db.speechSectionDao().get(snapshot.targetId) ?: return
                    db.withTransaction {
                        db.speechSectionDao().upsert(
                            section.copy(contentHtml = snapshot.previousHtml, updatedAt = now),
                        )
                        updateCardPayload(
                            messageId,
                            map,
                            card.copy(status = CardStatus.AVAILABLE, appliedAt = null),
                        )
                    }
                }
                CardTargetKind.NOTE -> {
                    val note = db.noteDao().get(snapshot.targetId) ?: return
                    db.withTransaction {
                        db.noteDao().upsert(
                            note.copy(richHtml = snapshot.previousHtml, updatedAt = now),
                        )
                        updateCardPayload(
                            messageId,
                            map,
                            card.copy(status = CardStatus.AVAILABLE, appliedAt = null),
                        )
                    }
                }
            }
            cardUndo.remove(messageId)
            cardRetry.remove(messageId)
            logCard(messageId, "UNDO", card, 0, undo = true)
            CardMetrics.undone()
            _cardEvents.tryEmit(CardUiEvent("Texto restaurado."))
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            cardRetry[messageId] = CardRetry.UNDO
            CardMetrics.failed("UNDO")
            updateCardPayload(messageId, map, card.copy(status = CardStatus.FAILED))
            _cardEvents.tryEmit(CardUiEvent("Não foi possível desfazer agora. Tente novamente."))
        }
    }

    private suspend fun applyCard(
        messageId: String,
        mode: CardInsertMode,
        gate: Boolean = false,
    ) {
        val nid = noteId ?: return
        val entity = db.chatDao().all(nid).firstOrNull { it.id == messageId } ?: return
        val map = ChatCodec.unescMap(entity.payload)
        val card = CardPayload.fromMap(map) ?: return
        val rawText = extractCardText(map["text"].orEmpty()) ?: return
        val bound = DeliveryProvenance.fromPayload(map)
        if (map.isCancelledTurn() || bound == null || bound.messageId != messageId ||
            !bound.authorizesCard(entity.noteId, cardTargetKey(card), rawText, entity.sectionId)
        ) {
            _cardEvents.tryEmit(
                CardUiEvent("Card sem proveniência verificável; não foi inserido."),
            )
            return
        }
        val eligible = ContentEligibilityGate.forCardInsert(
            rawText, bound.corpus, bound.questionRefs,
        )
        val topicEligible = ContentEligibilityGate.forTopicInsert(
            rawText, bound.corpus, bound.questionRefs,
        )
        if (!eligible.allowed || !topicEligible.allowed) {
            _cardEvents.tryEmit(
                CardUiEvent("Card sem proveniência verificável; não foi inserido."),
            )
            return
        }
        val text = eligible.text
        val now = System.currentTimeMillis()
        try {
            // HTML final do editor: markdown/HTML do card deixa de aparecer cru.
            val cardHtml = cardTextToEditorHtml(text)
            if (cardHtml.isBlank()) return
            val previousHtml: String
            val postHtml: String
            var stale = false
            var committed = false
            when (card.targetKind) {
                CardTargetKind.SECTION -> {
                    val section = card.targetId?.let { db.speechSectionDao().get(it) } ?: return
                    val currentHash = hashText(section.contentHtml)
                    val status = resolveCardStatus(
                        card,
                        targetExists = true,
                        currentTargetHash = currentHash,
                    )
                    if (!canInsertCard(status)) return
                    stale = status == CardStatus.STALE
                    if (mode == CardInsertMode.REPLACE &&
                        !canReplaceCard(status, currentHash == card.baseHash)
                    ) {
                        updateCardPayload(messageId, map, card.copy(status = CardStatus.STALE))
                        _cardEvents.tryEmit(
                            CardUiEvent("O texto mudou; substituição bloqueada."),
                        )
                        return
                    }
                    previousHtml = section.contentHtml
                    postHtml = if (mode == CardInsertMode.REPLACE) {
                        cardHtml
                    } else {
                        appendCardHtml(previousHtml, cardHtml)
                    }
                    val updated = section.copy(contentHtml = postHtml, updatedAt = now)
                    db.withTransaction {
                        db.speechSectionDao().upsert(updated)
                        updateCardPayload(
                            messageId,
                            map,
                            card.copy(status = CardStatus.APPLIED, appliedAt = now),
                        )
                    }
                    committed = true
                }
                CardTargetKind.NOTE -> {
                    val note = card.targetId?.let { db.noteDao().get(it) } ?: return
                    val currentHash = hashText(note.richHtml)
                    val status = resolveCardStatus(
                        card,
                        targetExists = true,
                        currentTargetHash = currentHash,
                    )
                    if (!canInsertCard(status)) return
                    stale = status == CardStatus.STALE
                    if (mode == CardInsertMode.REPLACE &&
                        !canReplaceCard(status, currentHash == card.baseHash)
                    ) {
                        updateCardPayload(messageId, map, card.copy(status = CardStatus.STALE))
                        _cardEvents.tryEmit(
                            CardUiEvent("O texto mudou; substituição bloqueada."),
                        )
                        return
                    }
                    previousHtml = note.richHtml
                    postHtml = if (mode == CardInsertMode.REPLACE) {
                        cardHtml
                    } else {
                        appendCardHtml(previousHtml, cardHtml)
                    }
                    val updated = note.copy(richHtml = postHtml, updatedAt = now)
                    db.withTransaction {
                        db.noteDao().upsert(updated)
                        updateCardPayload(
                            messageId,
                            map,
                            card.copy(status = CardStatus.APPLIED, appliedAt = now),
                        )
                    }
                    committed = true
                }
                null -> return
            }
            if (!committed) return
            cardUndo[messageId] = CardUndoSnapshot(
                targetKind = card.targetKind!!,
                targetId = card.targetId!!,
                previousHtml = previousHtml,
                postHash = hashText(postHtml),
            )
            cardRetry.remove(messageId)
            if (mode == CardInsertMode.REPLACE) {
                CardMetrics.replaced(confirmed = true, stale = stale, chars = text.length)
            } else {
                CardMetrics.applied(
                    action = "APPEND",
                    stale = stale,
                    undo = true,
                    chars = text.length,
                )
            }
            if (stale) CardMetrics.stale("APPEND", text.length)
            logCard(
                messageId,
                if (gate) "GATE_YES" else mode.name,
                card,
                text.length,
                stale = stale,
                undo = true,
                gate = gate,
            )
            _cardEvents.tryEmit(
                CardUiEvent(
                    if (mode == CardInsertMode.REPLACE) "Texto substituído." else "Texto inserido.",
                    undoMessageId = messageId,
                ),
            )
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            cardRetry[messageId] = CardRetry.INSERT
            CardMetrics.failed("INSERT")
            updateCardPayload(messageId, map, card.copy(status = CardStatus.FAILED))
            _cardEvents.tryEmit(CardUiEvent("Não foi possível inserir o texto. Tente novamente."))
        }
    }

    /** Telemetria do card: metadados apenas, nunca o texto. */
    private fun logCard(
        messageId: String,
        action: String,
        card: CardPayload,
        chars: Int,
        stale: Boolean = false,
        undo: Boolean = false,
        gate: Boolean = false,
    ) {
        android.util.Log.i(
            "CopilotCard",
            "card|msg=$messageId|turn=${card.turnId ?: "-"}|status=${card.status}|" +
                "target=${card.targetKind ?: "-"}:${card.targetId ?: "-"}|" +
                "source=${card.capturedFrom ?: "-"}|action=$action|stale=$stale|" +
                "undo=$undo|gate=$gate|chars=$chars",
        )
    }

    private suspend fun updateCardPayload(
        messageId: String,
        base: Map<String, String>,
        card: CardPayload,
    ) {
        val clean = base.filterKeys { !it.startsWith("card") }
        db.chatDao().updateMessagePayload(
            messageId,
            ChatCodec.escMap(clean + card.toMap()),
        )
    }

    private fun appendCardHtml(previous: String, cardHtml: String): String =
        if (previous.isBlank()) cardHtml
        else previous.trimEnd() + "\n" + cardHtml

    // ---------- conversa (chat colaborativo, salvo por nota) ----------

    data class ChatItem(
        val id: String,
        val fromMe: Boolean,
        val kind: String, // text | ideas | refs | bases | sections | draft | diagnosis
        val text: String = "",
        val section: String = "",
        /** Foco em que a mensagem foi produzida (null = discurso inteiro). */
        val sectionId: String? = null,
        val cards: List<IdeaCard> = emptyList(),
        val detectedJson: String = "",
        val slots: List<String> = emptyList(),
        val secItems: List<ChatCodec.SecItem> = emptyList(),
        val draftTitle: String = "",
        val draftItems: List<ChatCodec.DraftItem> = emptyList(),
        /** Origem da resposta (COPILOT default; LOCAL = retrieval/IA local). */
        val origin: MessageOrigin = MessageOrigin.COPILOT,
        /** #17-fix: tempo de resposta do assistente (ms), quando informado. */
        val durationMs: Long? = null,
        /** #26-fix-c: timestamp de criação (alvo do "Editar pergunta"). */
        val createdAt: Long = 0,
        /** #ui-polish: resposta cortada por limite de tokens ("Continuar"). */
        val isTruncated: Boolean = false,
        /** M1: id estável do turno (liga pergunta, streaming e resposta final). */
        val turnId: String = "",
        /** M1: duração do raciocínio para o resumo "Pensou por Xs". */
        val reasoningSeconds: Int = 0,
        /** M1.1: turno cancelado persistido (parcial + "Geração parada"). */
        val cancelled: Boolean = false,
        /** Card-first: payload do card (alvo, status, gate). */
        val cardPayload: CardPayload? = null,
        /** Card-first: alvo está vazio (rótulo "Usar este texto"). */
        val cardTargetEmpty: Boolean = false,
        /** Card-first: snapshot de undo existe NESTA sessão. */
        val cardCanUndo: Boolean = false,
        /** Mentor: diagnóstico estrutural decodificado (kind="diagnosis"). */
        val diagnosis: OutlineDiagnosis? = null,
        /** Mentor: coaching de um ponto decodificado (kind="coaching"). */
        val coaching: PointCoachingReport? = null,
        /** Mentor: revisão do texto de um ponto (kind="review"). */
        val review: PointReviewReport? = null,
    )

    private val _chatBusy = MutableStateFlow(false)
    val chatBusy = _chatBusy.asStateFlow()

    // ---------- #17-fix: chip Rápido/Profundo (per-session) ----------

    private val _thinkingMode = MutableStateFlow(ThinkingMode.DEFAULT)
    val thinkingMode: StateFlow<ThinkingMode> = _thinkingMode.asStateFlow()

    fun toggleThinkingMode() {
        _thinkingMode.value = _thinkingMode.value.toggled()
    }
    private val _noteText = MutableStateFlow("")
    private val _noteTitle = MutableStateFlow("")
    /** Título da nota para a top bar do fio único. */
    val noteTitle = _noteTitle.asStateFlow()
    private val _noteBody = MutableStateFlow("")

    /**
     * Fatia 5: bloco de contexto de prática (Treino/Palco) no prompt. Vazio
     * fora do Assistente. Não é resultado de treino — é readiness/prescrição.
     */
    private val _practiceContext = MutableStateFlow("")
    fun setPracticeContext(block: String?) {
        _practiceContext.value = block.orEmpty()
    }

    /**
     * Dossiê + snapshot de prática no mesmo contextBlock do LlmRequest.
     *
     * 1C.2.0: `includeApproach = false` produz o bloco de EVIDÊNCIAS do
     * verificador: omite a abordagem/memória de redação, mas preserva prosa,
     * refs e textos resolvidos do dossiê.
     */
    private fun contextBlockWithPractice(
        dossier: Dossier?,
        includeSpeakerNote: Boolean,
        includeApproach: Boolean = true,
    ): String? = listOfNotNull(
        dossier?.let {
            if (includeApproach) {
                dossierPromptBuilder.buildContextBlock(it, includeSpeakerNote)
            } else {
                dossierPromptBuilder.buildEvidenceBlock(it, includeSpeakerNote)
            }
        },
        _practiceContext.value.takeIf { it.isNotBlank() },
    ).joinToString("\n\n").ifBlank { null }

    // ---------- Fase 16: paridade com o chat da F15 ----------

    /**
     * Estados de geração do turno. `Error` e `Cancelled` liberam o composer —
     * é o bug que a F15 encontrou e corrigiu: o campo não pode ficar travado
     * depois de uma falha.
     */
    private val _runState = MutableStateFlow<ChatRunState>(ChatRunState.Idle)
    val runState = _runState.asStateFlow()

    /**
     * M1 — item único do turno. O parcial/reasoning não são mensagens: são o
     * corpo deste estado, com o mesmo `turnId` até DONE/CANCELLED/ERROR.
     */
    private val _activeTurn = MutableStateFlow<TurnUiState?>(null)
    val activeTurn = _activeTurn.asStateFlow()
    /** UX-A11Y-1 — Modo simples do Mentor, desativado por padrão. */
    val simpleMode: StateFlow<Boolean> =
        settings.simpleMode.stateIn(viewModelScope, SharingStarted.Eagerly, false)
    fun setSimpleMode(v: Boolean) = viewModelScope.launch { settings.setSimpleMode(v) }
    private var activeTurnProgressJob: Job? = null
    private var cancelledPersistJob: Job? = null
    /** BETA-TRUST/P1 — corpus do turno para sanear parcial e cancelamento. */
    private var activeDeliveryCorpus: List<String> = emptyList()
    private var activeQuestionRefs: List<String> = emptyList()
    /** P2: cache hidratado do payload persistido; nunca autoridade própria. */
    private val deliveryProvenance = mutableMapOf<String, DeliveryProvenance>()
    /** P10.2 — espelho do payload persistido para detectar cancelamento legado. */
    private val messagePayloads = mutableMapOf<String, Map<String, String>>()

    /** Fonte de verdade é o payload; o mapa só evita I/O nos call sites de UI. */
    private fun hydrateDeliveryProvenance(entities: List<com.bettertalker.app.data.db.ChatEntity>) {
        val ids = entities.map { it.id }.toSet()
        deliveryProvenance.clear()
        messagePayloads.clear()
        entities.forEach { entity ->
            val map = ChatCodec.unescMap(entity.payload)
            messagePayloads[entity.id] = map
            DeliveryProvenance.fromPayload(map)
                ?.takeIf { it.messageId == entity.id && it.noteId == noteId }
                ?.let { deliveryProvenance[entity.id] = it }
        }
    }
    private var currentTurnId: String? = null
    /** Card-first: alvo capturado no início da geração, nunca no clique. */
    private var activeCardTarget: CardTarget? = null
    /** P9 — origem volátil da sugestão; nunca persiste nem é reconstruída. */
    private var lastSuggestionNoteId: String? = null
    private var lastSuggestionScopeId: String? = null
    private data class CardUndoSnapshot(
        val targetKind: CardTargetKind,
        val targetId: String,
        val previousHtml: String,
        val postHash: String,
    )
    private val cardUndo = mutableMapOf<String, CardUndoSnapshot>()
    /** Qual ação falhou (insert/undo) para o "Tentar novamente" repetir a certa. */
    private enum class CardRetry { INSERT, UNDO }
    private val cardRetry = mutableMapOf<String, CardRetry>()
    /** Fase 3: evita repetir "stale/missing/superseded" a cada emissão. */
    private val cardStateLogged = mutableSetOf<String>()
    /** Card-first: avisos efêmeros (snackbar), sem criar mensagem no chat. */
    data class CardUiEvent(val message: String, val undoMessageId: String? = null)
    private val _cardEvents = MutableSharedFlow<CardUiEvent>(extraBufferCapacity = 4)
    val cardEvents: SharedFlow<CardUiEvent> = _cardEvents.asSharedFlow()
    /** Verificação warn-only por card; nunca altera o texto. */
    private val _cardVerifications = MutableStateFlow<Map<String, TextVerification>>(emptyMap())
    val cardVerifications = _cardVerifications.asStateFlow()
    private val _cardVerifying = MutableStateFlow<Set<String>>(emptySet())
    val cardVerifying = _cardVerifying.asStateFlow()
    private val _cardVerificationNotices = MutableStateFlow<Map<String, String>>(emptyMap())
    val cardVerificationNotices = _cardVerificationNotices.asStateFlow()

    /** M1 — carga inicial do fio: skeleton enquanto a primeira consulta chega. */
    private val _scopeLoading = MutableStateFlow(false)
    val scopeLoading = _scopeLoading.asStateFlow()

    /**
     * F2.1 — fases do provider on-device (só observa; o fluxo de send(),
     * answerRemote e persistência seguem intactos).
     */
    val localPhase: kotlinx.coroutines.flow.StateFlow<com.bettertalker.app.data.llm.LocalPhase> =
        com.bettertalker.app.data.llm.LocalProgress.phase
    val localPartial: kotlinx.coroutines.flow.StateFlow<String> =
        com.bettertalker.app.data.llm.LocalProgress.partialText
    /** Aviso de retry (orçamento/rede) — transitório, nunca persistido. */
    val localRetry: kotlinx.coroutines.flow.StateFlow<String?> =
        com.bettertalker.app.data.llm.LocalProgress.retryNotice
    /** Reasoning da tentativa atual — transitório, só UI durante o streaming. */
    val localReasoning: kotlinx.coroutines.flow.StateFlow<String> =
        com.bettertalker.app.data.llm.LocalProgress.reasoningText

    /** Mensagem que originou o turno atual, para "Tentar novamente". */
    private var lastUserMessage: String? = null

    /**
     * T1 (modo colar e conversar) — esboço colado íntegro, só na memória
     * (nunca persiste: sem draft, sem outline, sem attachment). Null = modo
     * padrão. Limpo em [clearChat]; novo colar substitui.
     */
    private var pasteBuffer: String? = null
    private val _pasteMode = MutableStateFlow(false)
    val pasteMode = _pasteMode.asStateFlow()

    /** Proveniência do último turno, para "Fontes e apoio" (§14 F15). */
    private val _chatEvidence = MutableStateFlow<List<EvidenceMeta>>(emptyList())
    val chatEvidence = _chatEvidence.asStateFlow()

    /**
     * C2.3 — status das fontes do ponto no último turno. É estado da tela,
     * nunca uma mensagem: não entra no histórico nem quebra o gate do "Sim".
     */
    private val _focusSources = MutableStateFlow<FocusSources?>(null)
    val focusSources = _focusSources.asStateFlow()
    private var lastFocusPack: ContextPack? = null
    private var lastFocusStructural: com.bettertalker.app.data.copilot.OutlineStructureContext? = null
    private var lastFocusQuestion: String = ""

    /**
     * Gate determinístico de fontes: pergunta específica que depende de ref
     * ausente/falha/ambígua fica aguardando uma decisão explícita. Não é
     * gated por `chatSetupSeen` — o card aparece enquanto houver bloqueio.
     */
    data class SourcesNeededUi(
        val question: String,
        val refs: List<NoteSource>,
        /** true quando veio de uma pergunta já enviada. */
        val pendingQuestion: Boolean = true,
    )

    private val _sourcesNeeded = MutableStateFlow<SourcesNeededUi?>(null)
    val sourcesNeeded = _sourcesNeeded.asStateFlow()

    private data class PendingSourceGate(
        val question: String,
        val historyBefore: List<ChatTurn>,
        val refs: List<NoteSource>,
    )

    private var pendingSourceGate: PendingSourceGate? = null
    /** Fontes dispensadas no turno "Continuar sem" (entram no prompt). */
    private var activeWaivedRefs: List<NoteSource> = emptyList()

    val evidenceSummary: kotlinx.coroutines.flow.StateFlow<String> =
        MutableStateFlow(provenanceSummary(emptyList())).also { s ->
            viewModelScope.launch { _chatEvidence.collect { s.value = provenanceSummary(it) } }
        }.asStateFlow()

    private val _activeBlockTitle = MutableStateFlow<String?>(null)

    /** Bloco em foco; o usuário nunca digita id de bloco. */
    val activeBlockTitle = _activeBlockTitle.asStateFlow()

    /**
     * Fase 18 §17: trecho selecionado no editor. Prioridade máxima no
     * contexto (seleção > bloco > discurso) — e o prompt recebe o MESMO
     * texto do rótulo, nunca o bloco inteiro rotulado de "seleção" (§16).
     */
    private val _selection = MutableStateFlow("")
    val selection = _selection.asStateFlow()

    /** Seleção capturada no editor para "Transformar em card". */
    data class EditorSelection(
        val text: String,
        val sectionId: String,
        val subPointId: String? = null,
    )
    /** Última seleção NÃO vazia; sobrevive à navegação até ser usada. */
    private var lastEditorSelection: EditorSelection? = null
    private val _canTransformSelection = MutableStateFlow(false)
    val canTransformSelection = _canTransformSelection.asStateFlow()

    fun setSelection(
        text: String,
        sectionId: String? = null,
        subPointId: String? = null,
    ) {
        val clean = text.trim().take(MAX_SELECTION_CHARS)
        _selection.value = clean
        if (clean.isNotBlank() && sectionId != null) {
            lastEditorSelection = EditorSelection(clean, sectionId, subPointId)
            _canTransformSelection.value = true
        }
    }

    /**
     * T2 (Bug #10) — foco do editor (seção ativa) informado pela rota do
     * editor. Sem isto, `currentFocusText()` caía no mdText (vazio nas notas
     * por seções) e "Criar proposta" sempre pedia seleção.
     */
    fun setActiveBlock(title: String?) {
        _activeBlockTitle.value = normalizeActiveBlockTitle(title)
    }

    /**
     * Provider do dossiê da seção ativa. Injetado pelo MainActivity via
     * `setDossierProvider { target -> editorVm.buildDossierFor(target) }`.
     *
     * Null quando o chat ainda não foi ligado a um editor.
     */
    private var dossierProvider: (suspend (DraftTarget?) -> Dossier?)? = null

    /**
     * Fase 3.5b.3: registra o provider do dossiê. Recebe o alvo explícito
     * (F2b); null = seleção viva do editor (comportamento anterior).
     */
    fun setDossierProvider(provider: suspend (DraftTarget?) -> Dossier?) {
        dossierProvider = provider
    }

    /**
     * Inicia a fila de drafts do "texto total" no editor. Injetado pelo
     * MainActivity via `setDraftQueueStarter { editorVm.startDraftQueue(it) }`.
     * Null = chat sem editor acoplado (orienta o usuário).
     */
    private var draftQueueStarter: ((List<DraftTarget>) -> Unit)? = null

    fun setDraftQueueStarter(starter: (List<DraftTarget>) -> Unit) {
        draftQueueStarter = starter
    }

    /** Monta o bloco de contexto do dossiê para o prompt do chat (F2b). Puro. */
    private val dossierPromptBuilder =
        com.bettertalker.app.data.planning.DefaultDossierPromptBuilder()

    /**
     * Último dossiê construído (para inspeção/debug; o consumo real via
     * prompt vem em 3.5d).
     */
    private var lastDossier: Dossier? = null

    /** Último dossiê adquirido no `send()` (null se indisponível). */
    fun lastBuiltDossier(): Dossier? = lastDossier

    /** Rótulo de contexto mostrado acima da conversa (§13 F15, §16 F18). */
    val contextLabelText: kotlinx.coroutines.flow.StateFlow<String> =
        MutableStateFlow(contextLabel(null, null)).also { s ->
        viewModelScope.launch {
            combine(_noteTitle, _activeBlockTitle, _selection) { title, block, sel ->
                contextLabel(block, title, sel)
            }.collect { s.value = it }
        }
    }.asStateFlow()

    /**
     * F20-D: última geração oratória da sessão (volátil por design).
     * É a fonte que faz "Melhore." continuar na mesma parte.
     */
    private var lastOratory: com.bettertalker.app.data.copilot.OratorySession.LastGeneration? = null

    /** Documento S-34 do turno corrente (para roteamento e geração). */
    private var _lastS34Document: com.bettertalker.app.data.s34.S34Document? = null

    /** Sugestões de continuação da F15, para reuso na UI. */
    val followUps: List<String> = FOLLOW_UP_SUGGESTIONS

    // ---------- Onboarding contextual F2a: prontidão + contexto empurrado ----------

    private val _readiness =
        MutableStateFlow<com.bettertalker.app.ui.editor.NoteReadiness?>(null)
    val readiness: StateFlow<com.bettertalker.app.ui.editor.NoteReadiness?> =
        _readiness.asStateFlow()

    private val _setupBannerDismissed = MutableStateFlow(false)
    val setupBannerDismissed: StateFlow<Boolean> = _setupBannerDismissed.asStateFlow()

    /**
     * T2 (chat minimalista): banner de setup só antes do primeiro uso.
     * Combina prontidão + dispensa volátil + flag persistida. Puro o
     * predicado ([shouldShowSetupBanner]), testável sem DataStore.
     */
    val showSetupBanner: StateFlow<Boolean> = combine(
        _readiness, _setupBannerDismissed, settings.chatSetupSeen
    ) { readiness, dismissed, seen ->
        shouldShowSetupBanner(
            isSetupComplete = readiness?.isSetupComplete ?: true,
            dismissed = dismissed,
            seen = seen,
        )
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), false)

    /**
     * Recebe o contexto empurrado pelo FAB do editor. A prontidão que
     * vem junto pode estar levemente defasada — [refreshReadiness]
     * confirma na entrada do chat.
     */
    /**
     * F2b: alvo empurrado pelo FAB (F2a). Volátil (vive no VM, como o
     * proposalUndo); `setPushedContext` é a única escrita. O `send()`
     * monta o dossiê a partir dele (precedência: alvo explícito >
     * seleção viva > nada). Fica até o próximo push; o VM é por nota,
     * então trocar de nota já limpa.
     */
    private var _pushedContext: ChatContext? = null

    /** 6.0a/foco: push novo consumido uma vez na entrada do chat. */
    private var _pushAppliedThisOpen = false
    /** 6.0a/foco: sessão de chat aberta (rotação não reaplica a entrada). */
    private var _openSessionKey: String? = null

    /**
     * #10c: último tópico focado — alvo do retorno quando o escopo volta de
     * "Discurso inteiro" para "Tópico".
     */
    private var _lastFocusedSectionId: String? = null

    /** 3.4: foco do próximo turno — Tópico (default) ou Discurso inteiro. */
    private val _focusMode = MutableStateFlow(FocusMode.SECTION)
    val focusMode: StateFlow<FocusMode> = _focusMode.asStateFlow()

    /**
     * F2.3: escopo da conversa atual. `null` = conversa global da nota;
     * caso contrário, o id da seção/tópico em foco. Mensagens de um tópico
     * não vazam para o histórico de outro.
     */
    private val _chatScope = MutableStateFlow<String?>(null)
    val chatScope: StateFlow<String?> = _chatScope.asStateFlow()

    /** #23-fix-c (G1): escopo capturado no INÍCIO do turno — a resposta cai
     *  na seção certa mesmo se o usuário swipar durante a geração. Limpo no
     *  fim do turno (posts fora dele voltam ao escopo vivo). */
    private var turnScope: String? = null

    /** #4 (UX S): job da geração atual — o botão "Parar" cancela por aqui. */
    private var currentGenerationJob: Job? = null

    private fun resetLocalProgress() {
        com.bettertalker.app.data.llm.LocalProgress.reset()
    }

    /**
     * Card-first: captura o alvo no INÍCIO da geração. Subponto não é alvo
     * de inserção nesta fase; o card aponta para a seção e guarda o rótulo
     * do foco ("Ponto 2").
     */
    private suspend fun captureCardTarget(
        target: DraftTarget?,
        dossier: Dossier?,
    ): CardTarget? {
        val nid = noteId ?: return null
        val now = System.currentTimeMillis()
        if (_focusMode.value == FocusMode.WHOLE) {
            val note = db.noteDao().get(nid) ?: return null
            return cardTargetForNote(
                noteId = nid,
                label = note.title,
                richHtml = note.richHtml,
                capturedFrom = CardCapturedFrom.WHOLE,
                capturedAt = now,
            )
        }
        // Fallback: o tópico aberto no chat também é alvo inequívoco.
        val sectionId = target?.sectionId
            ?: _pushedContext?.sectionId
            ?: _chatScope.value.takeIf { _focusMode.value == FocusMode.SECTION }
            ?: return null
        val section = db.speechSectionDao().get(sectionId) ?: return null
        val from = when {
            target is DraftTarget.SubPoint -> CardCapturedFrom.ACTIVE_BLOCK
            _selection.value.isNotBlank() -> CardCapturedFrom.SELECTION
            _pushedContext != null -> CardCapturedFrom.PUSH
            else -> CardCapturedFrom.ACTIVE_BLOCK
        }
        val focus = if (target is DraftTarget.SubPoint) {
            db.subPointDao().get(target.subPointId)?.let { "Ponto ${it.order + 1}" }
        } else {
            dossier?.currentSubPoint?.let { sub ->
                sub.outlineText.lineSequence().firstOrNull { it.isNotBlank() }?.take(40)
            }
        }
        return cardTargetForSection(
            sectionId = sectionId,
            label = section.title,
            contentHtml = section.contentHtml,
            capturedFrom = from,
            capturedAt = now,
            focusLabel = focus,
        )
    }

    private data class TurnProgress(
        val partial: String,
        val reasoning: String,
        val retryNotice: String?,
    )

    /**
     * M1 — espelha o streaming do provider no item do turno. O turno terminal
     * não regride; o coletor é cancelado no finally do send.
     */
    private fun startTurnProgress(turnId: String) {
        activeTurnProgressJob?.cancel()
        activeTurnProgressJob = viewModelScope.launch {
            var lastPhase: TurnPhase? = null
            kotlinx.coroutines.flow.combine(
                com.bettertalker.app.data.llm.LocalProgress.partialText,
                com.bettertalker.app.data.llm.LocalProgress.reasoningText,
                com.bettertalker.app.data.llm.LocalProgress.retryNotice,
            ) { partial, reasoning, retry ->
                TurnProgress(partial, reasoning, retry)
            }.collect { progress ->
                val current = _activeTurn.value ?: return@collect
                if (current.turnId != turnId) return@collect
                // JSON do outline é detalhe interno: nunca vira bolha, mesmo
                // se uma rota estruturada falhar antes do detach.
                val safePartial = if (looksLikeOutlineJson(progress.partial)) {
                    ""
                } else {
                    SourceFidelityGate.sanitizePartialForDisplay(
                        progress.partial, activeDeliveryCorpus, activeQuestionRefs,
                    )
                }
                val next = current.withProgress(
                    partial = safePartial,
                    reasoning = progress.reasoning,
                    retryNotice = progress.retryNotice,
                    now = System.currentTimeMillis(),
                )
                if (next.phase != lastPhase) {
                    android.util.Log.i(
                        "CopilotM1",
                        "turn=$turnId phase=${next.phase} " +
                            "partial=${next.partialText.length} " +
                            "reasoning=${next.reasoningText.length}",
                    )
                    lastPhase = next.phase
                }
                _activeTurn.value = next
            }
        }
    }

    /**
     * Rotas estruturadas usam o provider como gerador interno (JSON), não
     * como resposta do chat. Desliga o espelho de streaming antes de gerar:
     * o JSON não vira parcial nem sobrevive no turno cancelado; o card final
     * continua sendo postado normalmente.
     */
    private fun detachStructuredProgress() {
        activeTurnProgressJob?.cancel()
        activeTurnProgressJob = null
        com.bettertalker.app.data.llm.LocalProgress.reset()
        _activeTurn.value = _activeTurn.value?.let { turn ->
            if (!turn.isLive) {
                turn
            } else {
                turn.copy(
                    phase = TurnPhase.WAITING,
                    partialText = "",
                    reasoningText = "",
                    reasoningStartedAt = null,
                    reasoningEndedAt = null,
                    retryNotice = null,
                )
            }
        }
    }

    /**
     * F2.3: alvo atual do chat, para rotear inserções para o tópico certo.
     * null = chat global (mantém o comportamento legado de inserção).
     */
    fun currentTarget(): DraftTarget? {
        // T5: destino explícito do seletor do card (tópico escolhido).
        _insert.value?.targetSectionId?.let { return DraftTarget.Section(it) }
        val ctx = _pushedContext ?: return null
        val sectionId = ctx.sectionId ?: return null
        return if (ctx.subPointId != null) DraftTarget.SubPoint(sectionId, ctx.subPointId)
        else DraftTarget.Section(sectionId)
    }

    fun setPushedContext(ctx: ChatContext?) {
        _pushedContext = ctx
        _pushAppliedThisOpen = ctx != null
        // F2.3: a conversa segue o foco (tópico vs. global).
        _chatScope.value = ctx?.sectionId
        // #10c: entrada com tópico redefine o escopo para SECTION e memoriza
        // o último foco (alvo do toggle de volta). Push genérico (sem seção)
        // é discurso inteiro — não herda o SECTION da conversa anterior.
        if (ctx?.sectionId != null) {
            _lastFocusedSectionId = ctx.sectionId
            _focusMode.value = FocusMode.SECTION
        } else if (ctx != null) {
            _lastFocusedSectionId = null
            _focusMode.value = FocusMode.WHOLE
            _activeBlockTitle.value = null
        }
        _readiness.value = ctx?.readiness
        // Nova entrada no chat → banner volta (se ainda incompleto).
        _setupBannerDismissed.value = false
        // Header "Conversando sobre": resolução assíncrona (1-2 queries
        // Room); reset imediato evita rótulo stale da entrada anterior.
        _conversationLabel.value = null
        _topicName.value = null
        // T5: destinos do seletor (tópicos da nota) — relê a cada entrada.
        viewModelScope.launch { refreshInsertDestinations() }
        if (ctx != null) {
            viewModelScope.launch {
                _conversationLabel.value = resolveConversationLabel(ctx)
                // T4: nome do tópico para a confirmação da inserção.
                _topicName.value = currentTopicName()
            }
        }
    }

    /**
     * 6.0a/foco — chamado uma vez quando o chat entra na tela.
     *
     * - push novo do FAB/✨: mantém (one-shot);
     * - sem push e aberto a partir do editor: usa a seção ativa;
     * - menu/Assistente, nota trocada ou sessão diferente: discurso inteiro.
     */
    fun onChatOpened(
        sessionKey: String,
        activeSectionId: String?,
        openedFromEditor: Boolean,
    ) {
        if (!isNewChatEntrySession(_openSessionKey, sessionKey)) return
        _openSessionKey = sessionKey
        val focus = resolveChatEntryFocus(
            hasPendingPush = _pushAppliedThisOpen,
            activeSectionId = activeSectionId,
            guideSectionIds = _guideSections.value.map { it.id }.toSet(),
            openedFromEditor = openedFromEditor,
        )
        _pushAppliedThisOpen = false
        if (focus.keepPushed) return
        if (focus.sectionId != null) {
            viewModelScope.launch {
                applySectionFocus(focus.sectionId, emitScroll = false)
            }
        } else {
            _chatScope.value = null
            _pushedContext = null
            _focusMode.value = FocusMode.WHOLE
            _lastFocusedSectionId = null
            _activeBlockTitle.value = null
            _conversationLabel.value = null
            _topicName.value = null
        }
    }

    /** 6.0a/foco — ao sair do chat, nada de foco persistido para o próximo. */
    fun onChatClosed() {
        _openSessionKey = null
        _pushAppliedThisOpen = false
        _pushedContext = null
        _chatScope.value = null
        _lastFocusedSectionId = null
        _focusMode.value = FocusMode.WHOLE
        _activeBlockTitle.value = null
        _conversationLabel.value = null
        _topicName.value = null
    }

    /** Rótulo do alvo empurrado ("Conversando sobre: …"). Null = sem header. */
    private val _conversationLabel = MutableStateFlow<String?>(null)
    val conversationLabel: StateFlow<String?> = _conversationLabel.asStateFlow()

    /**
     * 3.4 — alterna a lente do próximo turno: Tópico ↔ Discurso inteiro.
     * A conversa NÃO muda; só prompt, alvo e chip.
     */
    fun toggleFocus() = viewModelScope.launch {
        if (_focusMode.value == FocusMode.SECTION) {
            setWholeFocusNow()
            return@launch
        }
        val target = focusRestoreTarget(
            lastFocused = _lastFocusedSectionId,
            sectionIds = _guideSections.value.map { it.id },
        ) ?: return@launch
        focusSection(target)
    }

    /** Chip: "Discurso inteiro" sem trocar/filtrar o fio. */
    fun selectWholeFocus() = viewModelScope.launch { setWholeFocusNow() }

    /** Chip: escolhe um tópico pelo menu, sem criar mensagem de anúncio. */
    fun selectFocusSection(sectionId: String) = viewModelScope.launch {
        focusSection(sectionId)
    }

    private fun setWholeFocusNow() {
        _focusMode.value = FocusMode.WHOLE
        _chatScope.value = null
        _pushedContext = null
    }

    // ---------- Modo guiado seção-a-seção: foco real ----------

    /**
     * Seções reais do editor (espelho via MainActivity — mesmo padrão do
     * `setSelection`). Base da navegação, do indicador e do gate; o dossiê
     * continua vindo do `dossierProvider` (fonte do conteúdo).
     */
    private val _guideSections = MutableStateFlow<List<SpeechSection>>(emptyList())
    val guideSections: StateFlow<List<SpeechSection>> = _guideSections.asStateFlow()

    fun setGuideSections(sections: List<SpeechSection>) {
        _guideSections.value = sections
    }

    /** Pedidos de foco do chat para o editor (rolagem). MainActivity repassa. */
    private val _focusRequests = MutableSharedFlow<String>(extraBufferCapacity = 1)
    val focusRequests: SharedFlow<String> = _focusRequests.asSharedFlow()

    /**
     * Troca a LENTE para a seção: dossiê (via `_pushedContext`, lido no
     * próximo `send()`) e rótulo acompanham. Não cria mensagem, não limpa a
     * lista e não interrompe geração. Emite o pedido de rolagem ao editor.
     */
    /**
     * 6.0.2: pedido explícito por número (“desenvolva o ponto 2”) troca o
     * foco ANTES do turno. Só vale com o substantivo (ponto/tópico/seção);
     * “2 minutos” não muda o foco. Regenerar/continuar não passam por aqui.
     */
    private suspend fun focusExplicitPoint(message: String) {
        val number = explicitSectionNumber(message) ?: return
        val target = _guideSections.value
            .filter { it.role == SectionRole.BODY }
            .sortedBy { it.order }
            .getOrNull(number - 1) ?: return
        if (target.id != _chatScope.value) {
            applySectionFocus(target.id, emitScroll = true)
        }
    }

    private suspend fun focusSection(sectionId: String) =
        applySectionFocus(sectionId, emitScroll = true)

    private suspend fun applySectionFocus(sectionId: String, emitScroll: Boolean) {
        val sections = _guideSections.value
        val idx = sections.indexOfFirst { it.id == sectionId }
        if (idx < 0) return
        _chatScope.value = sectionId
        _lastFocusedSectionId = sectionId
        _focusMode.value = FocusMode.SECTION
        // 6.0b/foco: o TÍTULO também acompanha a seção. Sem isto, o chip
        // mudava mas "Contexto:"/prompt continuavam no bloco anterior.
        _activeBlockTitle.value = normalizeActiveBlockTitle(sections[idx].title)
        val nid = noteId
        val readiness = _pushedContext?.readiness
            ?: nid?.let {
                repo.readNoteReadiness(
                    it,
                    sections.isNotEmpty(),
                    outlines.get(it)?.refsJson.orEmpty(),
                    noteTitle = _noteTitle.value,
                )
            }
            ?: return
        val ctx = ChatContext(sectionId = sectionId, subPointId = null, readiness = readiness)
        _pushedContext = ctx
        _conversationLabel.value = null
        _topicName.value = null
        _conversationLabel.value = resolveConversationLabel(ctx)
        _topicName.value = currentTopicName()
        if (emitScroll) _focusRequests.emit(sectionId)
    }

    /**
     * Executa a decisão de navegação (comandos de texto e botões da barra
     * usam este mesmo caminho). Retorna true = consumiu.
     */
    private suspend fun navigateSection(direction: GuideNavDirection): Boolean {
        val sections = _guideSections.value
        val target = resolveNavTarget(
            orderedIds = sections.map { it.id },
            currentId = _chatScope.value,
            direction = direction,
        )
        when (target) {
            is GuideNavTarget.MoveTo -> focusSection(target.sectionId)
            GuideNavTarget.NoNext -> postText(GUIDE_NO_NEXT_MESSAGE)
            GuideNavTarget.NoPrev -> postText(GUIDE_NO_PREV_MESSAGE)
            GuideNavTarget.NoSections -> postText(GUIDE_NO_FOCUS_MESSAGE)
        }
        return true
    }

    /** #25-fix-c: avança sem gate de aprovação (approvedAt virou legado). */
    fun nextSection() = viewModelScope.launch {
        navigateSection(GuideNavDirection.NEXT)
    }

    /** Volta uma seção. */
    fun previousSection() = viewModelScope.launch {
        navigateSection(GuideNavDirection.PREV)
    }

    // ---------- Fatia 4: navegação/mentoria ----------

    /**
     * Pedidos de navegação resolvidos (seção, Treino, Palco). A tela dona da
     * rota executa; o ViewModel não conhece NavController.
     */
    private val _navigationRequests =
        MutableSharedFlow<ResolvedChatNav>(extraBufferCapacity = 4)
    val navigationRequests: SharedFlow<ResolvedChatNav> =
        _navigationRequests.asSharedFlow()

    /** Próximo passo sugerido — só executa com o toque do usuário. */
    private val _nextStepSuggestion = MutableStateFlow<NextStepSuggestion?>(null)
    val nextStepSuggestion: StateFlow<NextStepSuggestion?> =
        _nextStepSuggestion.asStateFlow()

    fun dismissNextStepSuggestion() {
        _nextStepSuggestion.value = null
        lastSuggestionNoteId = null
        lastSuggestionScopeId = null
    }

    /**
     * Executa um comando de navegação determinístico. Retorna true = consumiu
     * (nunca vai ao LLM). Nada é editado aqui.
     */
    private suspend fun handleNavigation(action: ChatNavAction): Boolean {
        _nextStepSuggestion.value = null
        when (action) {
            is ChatNavAction.Section -> {
                val resolved = resolveNavSection(action)
                if (resolved == null) {
                    postText(navSectionMissingMessage(action), MessageOrigin.LOCAL)
                    return true
                }
                val (section, index) = resolved
                focusSection(section.id)
                postText("Abrindo ${sectionShortTitleFor(section)}…", MessageOrigin.LOCAL)
                _navigationRequests.emit(
                    ResolvedChatNav.OpenSection(
                        sectionId = section.id,
                        title = section.title,
                        sectionNumber = index + 1,
                    )
                )
            }
            ChatNavAction.Sources -> {
                postText("Mostrando as fontes da nota…", MessageOrigin.LOCAL)
                answerCheckRefs()
            }
            ChatNavAction.Train -> {
                _navigationRequests.emit(ResolvedChatNav.StartTrain)
            }
            ChatNavAction.Present -> {
                _navigationRequests.emit(ResolvedChatNav.OpenPresent)
            }
            ChatNavAction.NextStep -> {
                suggestNextStepNow()
            }
        }
        return true
    }

    // ---------- Mentor: diagnóstico do esboço ----------

    /**
     * Diagnóstico estrutural determinístico, read-only e offline.
     *
     * Não chama LLM, não usa RAG e não altera a nota. Reanalisar desativa o
     * diagnóstico anterior da nota para não empilhar cards.
     */
    private suspend fun runOutlineDiagnosis() {
        val started = System.currentTimeMillis()
        val nid = noteId ?: run {
            postText("Abra uma nota para diagnosticar o esboço.")
            return
        }
        val s34 = loadDiagnosisS34(nid)
        if (s34 != null) _lastS34Document = s34
        val tS34 = System.currentTimeMillis()
        val sections = db.speechSectionDao().forNote(nid).map { it.toDomain() }
        val tSections = System.currentTimeMillis()
        val subPoints = sections.associate { section ->
            section.id to db.subPointDao().forSection(section.id).map { it.toDomain() }
        }
        val tSubs = System.currentTimeMillis()
        val noteSources = diagnosisSources(nid)
        val tSources = System.currentTimeMillis()
        val counts = diagnosisSourceCounts(noteSources)
        val input = OutlineDiagnosisInputBuilder.build(
            s34 = s34,
            noteTitle = _noteTitle.value.ifBlank { db.noteDao().get(nid)?.title },
            sections = sections,
            subPointsBySection = subPoints,
            sourceCounts = counts,
        )
        val tInput = System.currentTimeMillis()
        val report = OutlineDiagnosisAnalyzer.analyze(input, System.currentTimeMillis())
        val tAnalyze = System.currentTimeMillis()

        db.chatDao().all(nid)
            .let(::diagnosisMessageIdsToDeactivate)
            .forEach { db.chatDao().deactivateMessage(it) }

        post(
            fromMe = false,
            kind = "diagnosis",
            payload = ChatCodec.escMap(
                mapOf(
                    "report" to OutlineDiagnosisCodec.encode(report),
                    "text" to report.summary,
                ),
            ),
            origin = MessageOrigin.LOCAL,
            targetScope = null,
            allowCard = false,
        )
        android.util.Log.i(
            "Mentor",
            "diagnosis|route=MENTOR|sections=${sections.size}|points=${report.points.size}|" +
                "subpoints=${subPoints.values.sumOf { it.size }}|refs=${counts.total}|" +
                "criteria=${report.criteria.count { it.level != DiagnosisLevel.OK }}|" +
                "overall=${report.overall}|s34Ms=${tS34 - started}|" +
                "sectionsMs=${tSections - tS34}|subsMs=${tSubs - tSections}|" +
                "sourcesMs=${tSources - tSubs}|inputMs=${tInput - tSources}|" +
                "analyzeMs=${tAnalyze - tInput}|ms=${System.currentTimeMillis() - started}",
        )
    }

    /** Reanalisar pelo card: gera um novo diagnóstico e desativa o anterior. */
    fun reanalyzeOutlineDiagnosis() = viewModelScope.launch {
        runOutlineDiagnosis()
    }

    /** “Mostrar fontes” do card: reusa o fluxo determinístico de sources. */
    fun showDiagnosisSources() = viewModelScope.launch {
        handleNavigation(ChatNavAction.Sources)
    }

    /** S-34 em foco primeiro; senão o primeiro anexo vinculado com outline. */
    private suspend fun loadDiagnosisS34(nid: String): S34Document? {
        _lastS34Document?.let { return it }
        val repo = com.bettertalker.app.data.repo.S34OutlineRepository(db.s34Dao())
        val linked = db.attachmentDao().all().filter { it.noteId == nid }
        linked.forEach { attachment ->
            repo.getBySource(attachment.id)?.let { return it }
        }
        // Anexo S-34 vinculado, mas ainda sem outline persistido: o card
        // precisa pedir reimportação, não "vincular" de novo.
        val s34WithoutOutline = linked.firstOrNull {
            com.bettertalker.app.data.util.PublicationFormatPolicy.isS34File(it.fileName)
        }
        return s34WithoutOutline?.let { attachment ->
            S34Document(
                id = "s34-no-structure-${attachment.id}",
                title = attachment.fileName,
                objective = null,
                sections = emptyList(),
            )
        }
    }

    // ---------- Mentor: coaching de um ponto ----------

    private suspend fun runPointCoaching(text: String) {
        val nid = noteId ?: run {
            postText("Abra uma nota para receber a mentoria do ponto.")
            return
        }
        val sections = db.speechSectionDao().forNote(nid).map { it.toDomain() }
        val body = sections.filter { it.role == SectionRole.BODY }.sortedBy { it.order }
        if (body.isEmpty()) {
            postText("Esta nota ainda não tem pontos de desenvolvimento.")
            return
        }
        val requested = com.bettertalker.app.data.copilot.OratorySession.requestedPoint(text)
        val target = if (requested != null) {
            body.getOrNull(requested - 1)
        } else {
            currentPointSection(sections)
        }
        if (target == null) {
            if (requested != null) {
                postText(
                    "Não encontrei o ponto $requested — esta nota tem ${body.size} ponto(s)."
                )
            } else {
                postText("Abra o ponto que você quer desenvolver e peça de novo.")
            }
            return
        }
        coachPoint(nid, target, body)
    }

    private suspend fun coachPoint(
        nid: String,
        target: SpeechSection,
        body: List<SpeechSection>,
    ) {
        if (target.role != SectionRole.BODY) {
            postText("O Mentor trabalha os pontos de desenvolvimento. Abra um ponto e peça de novo.")
            return
        }
        val pointNumber = body.indexOfFirst { it.id == target.id } + 1
        if (pointNumber <= 0) {
            postText("Não encontrei este ponto entre os pontos de desenvolvimento da nota.")
            return
        }
        val started = System.currentTimeMillis()
        val sourceCounts = diagnosisSourceCounts(diagnosisSources(nid))
        val subs = db.subPointDao().forSection(target.id).map { it.toDomain() }
        val snapshot = OutlineDiagnosisInputBuilder.build(
            s34 = null,
            noteTitle = _noteTitle.value.ifBlank { db.noteDao().get(nid)?.title },
            sections = listOf(target),
            subPointsBySection = mapOf(target.id to subs),
            sourceCounts = sourceCounts,
        ).sections.firstOrNull() ?: run {
            postText("Não consegui ler este ponto agora. Tente de novo.")
            return
        }
        val s34 = loadDiagnosisS34(nid)
        val s34Section = s34?.sections?.sortedBy { it.order }?.getOrNull(pointNumber - 1)
        val report = PointCoachingAnalyzer.analyze(
            PointCoachingInput(
                section = snapshot,
                pointNumber = pointNumber,
                s34Section = s34Section,
                sourceCounts = sourceCounts,
                nextPointTitle = body.getOrNull(pointNumber)?.title,
            ),
            now = System.currentTimeMillis(),
        )
        db.chatDao().all(nid)
            .let(::coachingMessageIdsToDeactivate)
            .forEach { db.chatDao().deactivateMessage(it) }
        post(
            fromMe = false,
            kind = "coaching",
            payload = ChatCodec.escMap(
                mapOf(
                    "report" to PointCoachingCodec.encode(report),
                    "text" to report.reading,
                ),
            ),
            origin = MessageOrigin.LOCAL,
            targetScope = null,
            allowCard = false,
        )
        val words = snapshot.bodyText.trim().split(Regex("\\s+")).count { it.isNotBlank() } +
            snapshot.subPoints.sumOf { sub ->
                sub.developedText.trim().split(Regex("\\s+")).count { it.isNotBlank() }
            }
        android.util.Log.i(
            "Mentor",
            "point|route=MENTOR|section=${target.id}|point=$pointNumber|" +
                "subs=${snapshot.subPoints.count { it.hasDevelopment }}/${snapshot.subPoints.size}|" +
                "words=$words|overall=${report.overall}|ms=${System.currentTimeMillis() - started}",
        )
    }

    private fun currentPointSection(sections: List<SpeechSection>): SpeechSection? {
        val candidates = listOfNotNull(_chatScope.value, _pushedContext?.sectionId)
        for (id in candidates) {
            sections.firstOrNull { it.id == id }?.let { return it }
        }
        return null
    }

    private fun diagnosisSourceCounts(sources: NoteSources): DiagnosisSourceCounts =
        DiagnosisSourceCounts(
            total = sources.total,
            resolved = sources.resolved,
            indexing = sources.pending,
            noText = sources.sources.count {
                it.citation.edition == EditionStatus.READY &&
                    it.citation.text == TextStatus.NOT_FOUND
            },
            blocking = sources.blocking.size,
            needsAction = sources.needsAction,
        )

    /** Reanalisar o coaching de um ponto pelo card. */
    fun reanalyzePointCoaching(sectionId: String) = viewModelScope.launch {
        val nid = noteId ?: return@launch
        val sections = db.speechSectionDao().forNote(nid).map { it.toDomain() }
        val body = sections.filter { it.role == SectionRole.BODY }.sortedBy { it.order }
        val target = body.firstOrNull { it.id == sectionId } ?: return@launch
        coachPoint(nid, target, body)
    }

    // ---------- Mentor: revisão do texto de um ponto ----------

    private suspend fun runPointReview(text: String) {
        val nid = noteId ?: run {
            postText("Abra uma nota para revisar o texto do ponto.")
            return
        }
        val sections = db.speechSectionDao().forNote(nid).map { it.toDomain() }
        val body = sections.filter { it.role == SectionRole.BODY }.sortedBy { it.order }
        if (body.isEmpty()) {
            postText("Esta nota ainda não tem pontos de desenvolvimento.")
            return
        }
        val requested = com.bettertalker.app.data.copilot.OratorySession.requestedPoint(text)
        val target = if (requested != null) {
            body.getOrNull(requested - 1)
        } else {
            currentPointSection(sections)
        }
        if (target == null) {
            if (requested != null) {
                postText(
                    "Não encontrei o ponto $requested — esta nota tem ${body.size} ponto(s)."
                )
            } else {
                postText("Abra o ponto que você quer revisar e peça de novo.")
            }
            return
        }
        reviewPoint(nid, target, body, text)
    }

    private suspend fun reviewPoint(
        nid: String,
        target: SpeechSection,
        body: List<SpeechSection>,
        request: String?,
    ) {
        if (target.role != SectionRole.BODY) {
            postText("O Mentor revisa os pontos de desenvolvimento. Abra um ponto e peça de novo.")
            return
        }
        val pointNumber = body.indexOfFirst { it.id == target.id } + 1
        if (pointNumber <= 0) {
            postText("Não encontrei este ponto entre os pontos de desenvolvimento da nota.")
            return
        }
        val started = System.currentTimeMillis()
        val sourceCounts = diagnosisSourceCounts(diagnosisSources(nid))
        val subs = db.subPointDao().forSection(target.id).map { it.toDomain() }
        val snapshot = OutlineDiagnosisInputBuilder.build(
            s34 = null,
            noteTitle = _noteTitle.value.ifBlank { db.noteDao().get(nid)?.title },
            sections = listOf(target),
            subPointsBySection = mapOf(target.id to subs),
            sourceCounts = sourceCounts,
        ).sections.firstOrNull() ?: run {
            postText("Não consegui ler este ponto agora. Tente de novo.")
            return
        }
        val s34 = loadDiagnosisS34(nid)
        val s34Section = matchS34SectionForPoint(target.title, s34?.sections)
        val report = PointReviewAnalyzer.analyze(
            PointReviewInput(
                section = snapshot,
                pointNumber = pointNumber,
                s34Section = s34Section,
                sourceCounts = sourceCounts,
                nextPointTitle = body.getOrNull(pointNumber)?.title,
            ),
            now = System.currentTimeMillis(),
        )
        val remote = providerSource.resolveRemote(settings, app)
        val words = pointReviewWordCount(snapshot)
        val hasKey = remote.apiKey.isNotBlank()
        val canQuality = shouldRequestPointQuality(words, hasKey)
        val rewriteRequested = request?.let(::isPointRewriteRequest) == true
        val reductionPercent = request?.let(::requestedReductionPercent)
        val hasDraft = pointReviewDraftText(snapshot).isNotBlank()
        val canRewrite = rewriteRequested && hasKey && hasDraft
        val textHash = pointReviewTextHash(snapshot)
        val reportWithQuality = report.copy(
            qualityStatus = when {
                rewriteRequested -> PointQualityStatus.SKIPPED
                canQuality -> PointQualityStatus.PENDING
                else -> PointQualityStatus.SKIPPED
            },
            qualityError = when {
                rewriteRequested && !hasKey ->
                    "Reescrita pedida, mas falta configurar a chave de IA."
                rewriteRequested ->
                    "Reescrita solicitada: a revisão do corpo exige proveniência de um " +
                        "card/rascunho anterior; use \"Revise o rascunho acima\"."
                else -> pointQualitySkipReason(words, hasKey)
            },
            qualityTextHash = textHash,
            qualityStartedAt = if (!rewriteRequested && canQuality) started else null,
        )
        db.chatDao().all(nid)
            .let(::reviewMessageIdsToDeactivate)
            .forEach { db.chatDao().deactivateMessage(it) }
        val messageId = post(
            fromMe = false,
            kind = "review",
            payload = ChatCodec.escMap(
                mapOf(
                    "report" to PointReviewCodec.encode(reportWithQuality),
                    "text" to reportWithQuality.reading,
                ),
            ),
            origin = MessageOrigin.LOCAL,
            targetScope = null,
            allowCard = false,
        )
        android.util.Log.i(
            "Mentor",
            "review|route=MENTOR|section=${target.id}|point=$pointNumber|" +
                "strengths=${report.strengths.size}|improvements=${report.improvements.size}|" +
                "overall=${report.overall}|quality=${reportWithQuality.qualityStatus}|" +
                "s34=${if (s34Section != null) "matched" else "unavailable"}|" +
                "words=$words|ms=${System.currentTimeMillis() - started}",
        )
        if (canRewrite && messageId != null) {
            launchPointRewrite(
                target = target,
                section = snapshot,
                s34 = s34,
                s34Section = s34Section,
                deterministic = reportWithQuality,
                sourceCounts = sourceCounts,
                remote = remote,
                reductionPercent = reductionPercent,
                nextPointTitle = body.getOrNull(pointNumber)?.title,
            )
        } else if (rewriteRequested && !canRewrite) {
            postText(
                if (!hasKey) {
                    "Configure a chave de IA na tela Modelo IA para eu entregar o texto revisado."
                } else {
                    "Este ponto ainda não tem texto desenvolvido para eu revisar."
                }
            )
        } else if (canQuality && messageId != null) {
            launchQualityReview(
                nid = nid,
                target = target,
                section = snapshot,
                s34 = s34,
                s34Section = s34Section,
                deterministic = reportWithQuality,
                sourceCounts = sourceCounts,
                messageId = messageId,
                remote = remote,
                expectedTextHash = textHash,
                nextPointTitle = body.getOrNull(pointNumber)?.title,
            )
        }
    }

    /** Reanalisar a revisão de um ponto pelo card. */
    fun reanalyzePointReview(sectionId: String) = viewModelScope.launch {
        val nid = noteId ?: return@launch
        val sections = db.speechSectionDao().forNote(nid).map { it.toDomain() }
        val body = sections.filter { it.role == SectionRole.BODY }.sortedBy { it.order }
        val target = body.firstOrNull { it.id == sectionId } ?: return@launch
        reviewPoint(nid, target, body, null)
    }

    private data class RecoveredPointDraft(
        /** Identidade persistida da mensagem-fonte (proveniência). */
        val messageId: String,
        val text: String,
        /** Rótulo do alvo do card anterior; "· Para:" indica foco em subponto. */
        val targetLabel: String?,
        /** Alvo persistido do card-fonte; `null` = NO_TARGET. */
        val targetKey: String?,
    )

    /**
     * Recupera o texto e o rótulo do alvo do card anterior pelo contrato
     * central de referência (`ConversationalReferentRecovery`): identidade,
     * escopo, supersessão e alvo comprovado. Sem candidato elegível, devolve
     * null (fail-closed); nunca cai em card antigo por omissão.
     */
    private suspend fun recoverPreviousPointDraft(
        nid: String,
        sectionId: String?,
    ): RecoveredPointDraft? {
        val messages = db.chatDao().all(nid).map { e ->
            ConversationalReferentRecovery.Message(
                id = e.id,
                noteId = e.noteId,
                sectionId = e.sectionId,
                payload = ChatCodec.unescMap(e.payload),
                createdAt = e.createdAt,
                active = e.isActive,
            )
        }
        val targets = buildMap {
            db.speechSectionDao().forNote(nid).forEach { s ->
                put(
                    "${CardTargetKind.SECTION.name}:${s.id}",
                    ConversationalReferentRecovery.TargetState(
                        exists = true,
                        currentHash = hashText(s.contentHtml),
                    ),
                )
            }
            db.noteDao().get(nid)?.let { n ->
                put(
                    "${CardTargetKind.NOTE.name}:${n.id}",
                    ConversationalReferentRecovery.TargetState(
                        exists = true,
                        currentHash = hashText(n.richHtml),
                    ),
                )
            }
        }
        val outcome = ConversationalReferentRecovery.recover(
            messages = messages,
            context = ConversationalReferentRecovery.Context(
                noteId = nid,
                sectionId = sectionId,
                targets = targets,
            ),
        )
        val found = outcome as? ConversationalReferentRecovery.Outcome.Found
            ?: return null
        val text = found.text?.takeIf { it.isNotBlank() } ?: return null
        return RecoveredPointDraft(
            messageId = found.messageId,
            text = text,
            targetLabel = found.card.targetLabel,
            targetKey = cardTargetKey(found.card),
        )
    }

    /**
     * AI-09 (pedido real "Revise o rascunho acima"): usa o card/rascunho
     * anterior do histórico como texto-fonte. O destino é o ponto em foco,
     * quando existe; sem foco, o texto é oferecido sem aplicação automática.
     */
    private suspend fun runDraftRewrite(
        draft: String,
        request: String,
        hasSubPointContext: Boolean,
        previousTargetLabel: String?,
        sourceMessageId: String,
        sourceTargetKey: String?,
        recoveryScope: String?,
    ) {
        val nid = noteId ?: run {
            postText("Abra uma nota para receber o texto revisado.")
            return
        }
        // P5 — checa proveniência e elegibilidade ANTES do provider.
        val earlySource = deliveryProvenanceFor(sourceMessageId)
        val earlyTargetMismatch = sourceTargetKey != null &&
            earlySource?.targetKey != null && earlySource.targetKey != sourceTargetKey
        // P21.1 — a fonte efetiva é o texto PERSISTIDO da mensagem referida,
        // não o texto que o recovery/supersessão eventualmente selecionou.
        val persistedDraft = db.chatDao().get(sourceMessageId)
            ?.let { ChatCodec.unescMap(it.payload).contentForProvenance() }
            ?.takeIf { it.isNotBlank() }
        val effectiveDraft = persistedDraft ?: draft
        val earlyEligible = earlySource != null && !earlySource.rejected &&
            earlySource.messageId == sourceMessageId && earlySource.noteId == nid &&
            earlySource.scopeId == recoveryScope && earlySource.binds(effectiveDraft) &&
            !earlyTargetMismatch && ContentEligibilityGate.forDraftReview(
                effectiveDraft, earlySource.corpus, earlySource.questionRefs,
            ).allowed
        if (!earlyEligible) {
            postText("Fonte rejeitada ou sem proveniência válida; nenhuma revisão foi gerada.")
            return
        }
        val remote = providerSource.resolveRemote(settings, app)
        if (!providerSource.useRemoteRoute(remote)) {
            postText("Configure a chave de IA na tela Modelo IA para eu entregar o texto revisado.")
            return
        }
        // BETA-PEDAGOGY/P4 — a revisão só existe com a proveniência
        // persistida do card original. Sem vínculo íntegro, não gastamos LLM
        // nem oferecemos card: falha fechada, nunca corpus vivo como fallback.
        val sourceProvenance = deliveryProvenanceFor(sourceMessageId)
        val sourceTargetMismatch = sourceTargetKey != null &&
            sourceProvenance?.targetKey != null &&
            sourceProvenance.targetKey != sourceTargetKey
        if (sourceProvenance == null ||
            sourceProvenance.messageId != sourceMessageId ||
            sourceProvenance.noteId != nid ||
            sourceProvenance.scopeId != recoveryScope ||
            !sourceProvenance.binds(effectiveDraft) ||
            sourceTargetMismatch
        ) {
            postText(
                "Não consegui validar a proveniência do rascunho anterior. " +
                    "Gere o rascunho novamente e peça a revisão; nenhum card foi criado."
            )
            android.util.Log.w(
                "Mentor",
                "rewrite|status=PROVENANCE_INVALID|source=$sourceMessageId|" +
                    "noteOk=${sourceProvenance?.noteId == nid}|" +
                    "scopeOk=${sourceProvenance?.scopeId == recoveryScope}|" +
                    "hashOk=${sourceProvenance?.binds(effectiveDraft) == true}|" +
                    "targetOk=${!sourceTargetMismatch}",
            )
            return
        }
        val sections = db.speechSectionDao().forNote(nid).map { it.toDomain() }
        val body = sections.filter { it.role == SectionRole.BODY }.sortedBy { it.order }
        val targetId = _chatScope.value ?: _pushedContext?.sectionId
        val target = targetId?.let { id -> sections.firstOrNull { it.id == id } }
        val pointNumber = target
            ?.let { t -> body.indexOfFirst { it.id == t.id } + 1 }
            ?.takeIf { it > 0 }
            ?: 1
        val draftPlain = htmlToPlainText(effectiveDraft).trim()
        if (draftPlain.isBlank()) {
            postText("O rascunho anterior está vazio; não há texto para revisar.")
            return
        }
        val s34 = loadDiagnosisS34(nid)
        val s34Section = target?.let { matchS34SectionForPoint(it.title, s34?.sections) }
        val snapshot = NoteSectionSnapshot(
            id = target?.id ?: "draft",
            order = target?.order ?: pointNumber,
            role = target?.role ?: SectionRole.BODY,
            title = target?.title ?: "Rascunho anterior",
            minutes = target?.minutes ?: 5,
            bodyText = draftPlain,
            objective = target?.objective,
        )
        val words = pointReviewDraftWordCount(snapshot)
        val targetDecision = decidePointRewriteTarget(
            hasSectionContext = target != null,
            hasSubPointContext = hasSubPointContext,
            request = request,
            previousTargetLabel = previousTargetLabel,
        )
        val report = PointReviewReport(
            sectionId = snapshot.id,
            pointNumber = pointNumber,
            title = snapshot.title,
            minutes = snapshot.minutes,
            overall = DiagnosisLevel.OK,
            reading = "Rascunho anterior · $words palavra(s)",
            strengths = emptyList(),
            improvements = emptyList(),
            nextStep = PointReviewNextStep.OpenEditor(
                sectionId = snapshot.id,
                title = snapshot.title,
                sectionNumber = pointNumber,
            ),
            generatedAt = System.currentTimeMillis(),
        )
        launchPointRewrite(
            target = target,
            section = snapshot,
            s34 = s34,
            s34Section = s34Section,
            deterministic = report,
            sourceCounts = DiagnosisSourceCounts.NONE,
            remote = remote,
            reductionPercent = requestedReductionPercent(request),
            nextPointTitle = target?.let { body.getOrNull(pointNumber)?.title },
            targetDecision = targetDecision,
            sourceProvenance = sourceProvenance,
            sourceText = effectiveDraft,
            sourceTargetKey = sourceTargetKey,
        )
    }

    /** Confere o vínculo persistido recém-criado pelo `post` da revisão. */
    private suspend fun rewriteProvenanceStored(
        messageId: String,
        expectedText: String,
        expectedTargetKey: String?,
        expectedScope: String?,
        source: DeliveryProvenance,
    ): Boolean {
        val stored = deliveryProvenanceFor(messageId) ?: return false
        return stored.matchesRewritten(
            messageId = messageId,
            expectedText = expectedText,
            expectedTargetKey = expectedTargetKey,
            expectedScope = expectedScope,
            source = source,
        )
    }

    /**
     * AI-09 — entrega o TEXTO revisado como card de substituição.
     *
     * A validação (redução pedida + referências preservadas) é
     * determinística e acontece ANTES de oferecer o card; texto que não
     * cumpre o pedido não vira proposta aplicável. Quando o alvo é subponto
     * ou ambíguo, o texto é oferecido sem aplicação automática. A revisão
     * herda a proveniência persistida do card-fonte; sem ela, falha fechada.
     */
    private suspend fun launchPointRewrite(
        target: SpeechSection?,
        section: NoteSectionSnapshot,
        s34: S34Document?,
        s34Section: S34Section?,
        deterministic: PointReviewReport,
        sourceCounts: DiagnosisSourceCounts,
        remote: ProviderFactory.RemoteConfig,
        reductionPercent: Int?,
        nextPointTitle: String?,
        targetDecision: PointRewriteTargetDecision = PointRewriteTargetDecision(
            scope = PointRewriteTargetScope.BODY,
            autoApply = true,
            notice = "",
        ),
        /** Proveniência persistida da mensagem/card-fonte; obrigatória. */
        sourceProvenance: DeliveryProvenance? = null,
        /** Texto original efetivamente revisado (hash conferido na fonte). */
        sourceText: String? = null,
        /** Alvo persistido do card-fonte (identidade conferida). */
        sourceTargetKey: String? = null,
    ) {
        // Mantém o card no MESMO turno do pedido (e cancela junto com ele):
        // um card que chega depois do turno encerrado perderia o vínculo de
        // consentimento e de escopo.
        kotlinx.coroutines.coroutineScope {
            val started = System.currentTimeMillis()
            val noteIdForPost = noteId
            val currentScope = turnScope ?: _chatScope.value ?: _pushedContext?.sectionId
            val source = sourceProvenance
            val sourceBody = sourceText
            val scopeMismatch = source?.scopeId != null && source.scopeId != currentScope
            val missingSource = source == null || sourceBody == null
            val sourceEligible = source != null && sourceBody != null &&
                !source.rejected &&
                ContentEligibilityGate.forDraftReview(
                    sourceBody, source.corpus, source.questionRefs,
                ).allowed
            val invalidSource = source == null || sourceBody == null || noteIdForPost == null ||
                source.messageId.isBlank() ||
                source.noteId != noteIdForPost ||
                scopeMismatch ||
                !source.binds(sourceBody) ||
                source.targetKey != sourceTargetKey ||
                messagePayloads[source.messageId]?.isCancelledTurn() == true ||
                !sourceEligible
            if (invalidSource) {
                postText(
                    if (missingSource) {
                        "A revisão com card exige um rascunho/card anterior com " +
                            "proveniência verificável. Gere o rascunho e peça " +
                            "\"Revise o rascunho acima\"."
                    } else {
                        "Não consegui validar a proveniência do rascunho original. " +
                            "Gere o rascunho novamente e peça a revisão; nenhum card foi criado."
                    }
                )
                android.util.Log.w(
                    "Mentor",
                    "rewrite|status=PROVENANCE_INVALID|source=${source?.messageId ?: "—"}|" +
                        "noteOk=${source?.noteId == noteIdForPost}|" +
                        "scopeOk=${!scopeMismatch}|" +
                        "hashOk=${source?.binds(sourceBody ?: "") == true}|" +
                        "targetOk=${source?.targetKey == sourceTargetKey}",
                )
                return@coroutineScope
            }
            // O escopo persistido da fonte é a autoridade; o escopo vivo só
            // completa quando a fonte era global.
            val scopeForPost = source.scopeId ?: currentScope
            val context = PointReviewQualityContext(
                pointNumber = deterministic.pointNumber,
                title = deterministic.title,
                minutes = deterministic.minutes,
                noteTitle = noteIdForPost?.let { db.noteDao().get(it)?.title }
                    ?: _noteTitle.value,
                s34Objective = s34?.objective,
                s34Section = s34Section,
                section = section,
                deterministic = deterministic,
                sourceCounts = sourceCounts,
                nextPointTitle = nextPointTitle,
            )
            val prompts = buildPointReviewRewritePrompts(context, reductionPercent)
            val targetId = target?.id ?: "draft"
            // O alvo é capturado ANTES do LLM: o texto revisado corresponde
            // ao snapshot que entrou no prompt, não a uma edição posterior.
            // Sem seção em foco (rascunho vindo do histórico), o card nasce
            // NO_TARGET e o usuário escolhe o destino.
            val cardTarget = target?.let { t ->
                cardTargetForSection(
                    sectionId = t.id,
                    label = t.title,
                    contentHtml = t.contentHtml,
                    capturedFrom = CardCapturedFrom.ACTIVE_BLOCK,
                    capturedAt = System.currentTimeMillis(),
                )
            }
            val currentTargetKey = cardTarget?.let { "${it.kind.name}:${it.id}" }
            if (targetDecision.autoApply &&
                (cardTarget == null ||
                    (source.targetKey != null && source.targetKey != currentTargetKey))
            ) {
                postText(
                    "O alvo do rascunho não corresponde ao ponto em foco. " +
                        "Abra o ponto correto e peça a revisão novamente; nenhum card foi criado."
                )
                android.util.Log.w(
                    "Mentor",
                    "rewrite|status=TARGET_MISMATCH|source=${source.messageId}|" +
                        "sourceTarget=${source.targetKey ?: "—"}|" +
                        "currentTarget=${currentTargetKey ?: "—"}",
                )
                return@coroutineScope
            }
            try {
                val provider = providerSource.createFor(
                    remote.copy(model = DeepSeekProvider.MODEL_FLASH),
                    app,
                )
                val maxTokens = ((prompts.maxWords * 2) + 400).coerceIn(600, 3_000)
                val res = provider.generate(
                    LlmRequest(
                        text = "",
                        action = LlmAction.CHAT,
                        message = "",
                        responseFormat = ResponseFormat.TEXT,
                        maxOutputTokens = maxTokens,
                        maxOutputTokensCap = 3_500,
                        timeoutMs = 20_000,
                        maxAttempts = 1,
                        customSystemPrompt = prompts.system,
                        customUserPrompt = prompts.user,
                        silentProgress = true,
                    )
                )
                val revised = extractPointRewriteText(res.text)
                if (revised == null) {
                    postText(
                        "O modelo devolveu análise em vez do texto revisado. " +
                            "Tente de novo; não ofereci nenhum card."
                    )
                    android.util.Log.w(
                        "Mentor",
                        "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                            "status=NO_CARD|chars=${res.text.length}|" +
                            "ms=${res.meta.durationMs}",
                    )
                    return@coroutineScope
                }
                val validation = validatePointRewrite(prompts, revised)
                if (!validation.ok) {
                    postText(
                        "Não entreguei o card: ${validation.reason} " +
                            "O texto original continua intacto."
                    )
                    android.util.Log.w(
                        "Mentor",
                        "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                            "status=INVALID|words=${validation.wordCount}|" +
                            "min=${validation.minWords}|max=${validation.maxWords}|" +
                            "missing=${validation.missingRefs.size}|new=${validation.newRefs.size}|" +
                            "ms=${res.meta.durationMs}|reason=${validation.reason}",
                    )
                    return@coroutineScope
                }
                val hasDevelopedSubpoints = target?.let { t ->
                    db.subPointDao().forSection(t.id).any { it.developedHtml.isNotBlank() }
                } ?: section.subPoints.any { it.hasDevelopment }
                val prefix = if (!targetDecision.autoApply) {
                    targetDecision.notice.ifBlank {
                        "Versão revisada (não aplicada automaticamente):"
                    }
                } else {
                    ""
                }
                // Releitura obrigatória no fim do turno: se o card-fonte foi
                // editado durante a geração, o vínculo antigo não é reutilizado.
                val liveSource = deliveryProvenanceFor(source.messageId)
                if (liveSource == null ||
                    liveSource.noteId != noteIdForPost ||
                    liveSource.targetKey != sourceTargetKey ||
                    liveSource.contentSha256 != source.contentSha256 ||
                    liveSource.corpus != source.corpus ||
                    liveSource.questionRefs != source.questionRefs ||
                    !liveSource.binds(sourceBody)
                ) {
                    postText(
                        "A proveniência do rascunho mudou durante a revisão; " +
                            "nenhum card foi criado. Gere o rascunho novamente."
                    )
                    android.util.Log.w(
                        "Mentor",
                        "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                            "status=PROVENANCE_STALE|source=${source.messageId}",
                    )
                    return@coroutineScope
                }
                val trustedSource = liveSource
                // BETA-TRUST/P2/P4 — o texto revisado é revalidado pelo MESMO
                // gate central, usando SOMENTE o corpus/refs da proveniência
                // original. Nunca o corpus vivo nem o próprio texto revisado.
                val gateCorpus = trustedSource.corpus
                val gateRefs = trustedSource.questionRefs
                val central = if (targetDecision.autoApply) {
                    val cardGate = ContentEligibilityGate.forCardInsert(
                        revised, gateCorpus, gateRefs,
                    )
                    val topicGate = ContentEligibilityGate.forTopicInsert(
                        revised, gateCorpus, gateRefs,
                    )
                    if (!cardGate.allowed || !topicGate.allowed) {
                        postText(
                            "O gate central não liberou o texto revisado; nenhum card foi criado. " +
                                "Verifique as fontes e tente novamente."
                        )
                        android.util.Log.w(
                            "Mentor",
                            "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                                "status=GATE_BLOCKED|source=${source.messageId}|" +
                                "findings=${cardGate.findings.size + topicGate.findings.size}",
                        )
                        return@coroutineScope
                    }
                    cardGate
                } else {
                    val draftGate = ContentEligibilityGate.forDraftReview(
                        revised, gateCorpus, gateRefs,
                    )
                    if (!draftGate.allowed) {
                        postText(
                            "O gate central não liberou o texto revisado; nada foi entregue. " +
                                "Verifique as fontes e tente novamente."
                        )
                        android.util.Log.w(
                            "Mentor",
                            "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                                "status=GATE_BLOCKED_TEXT|source=${source.messageId}|" +
                                "findings=${draftGate.findings.size}",
                        )
                        return@coroutineScope
                    }
                    draftGate
                }
                val delivered = stripInternalTags(central.text).trim()
                if (delivered.isBlank()) {
                    postText("O gate central esvaziou o texto revisado; nada foi entregue.")
                    android.util.Log.w(
                        "Mentor",
                        "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                            "status=GATE_EMPTY|source=${source.messageId}",
                    )
                    return@coroutineScope
                }
                val deliveryValidation = validatePointRewrite(prompts, delivered)
                if (!deliveryValidation.ok) {
                    postText(
                        "O texto revisado deixou de cumprir o pedido após o gate central: " +
                            "${deliveryValidation.reason} Nenhum card foi criado."
                    )
                    android.util.Log.w(
                        "Mentor",
                        "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                            "status=DELIVERY_INVALID|source=${source.messageId}|" +
                            "reason=${deliveryValidation.reason}",
                    )
                    return@coroutineScope
                }
                val textForProvenance = if (targetDecision.autoApply) {
                    delivered
                } else {
                    "$prefix\n$delivered"
                }
                val targetKeyForProvenance = if (targetDecision.autoApply) {
                    currentTargetKey
                } else {
                    null
                }
                // Texto-only não cria card: `targetKey = null` não é troca de
                // alvo. Só o card com REPLACE mantém o alvo da fonte.
                val explicitTargetChange = !targetDecision.autoApply
                val preflight = DeliveryProvenance.rewriteFrom(
                    source = trustedSource,
                    sourceText = sourceBody,
                    revisedText = textForProvenance,
                    messageId = "preflight",
                    turnId = currentTurnId,
                    noteId = noteIdForPost,
                    scopeId = scopeForPost,
                    targetKey = targetKeyForProvenance,
                    boundAt = System.currentTimeMillis(),
                    explicitTargetChange = explicitTargetChange,
                )
                if (preflight == null) {
                    postText(
                        "Não consegui criar a proveniência da revisão; nenhum card foi criado."
                    )
                    android.util.Log.w(
                        "Mentor",
                        "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                            "status=PROVENANCE_PREFLIGHT_NULL|source=${source.messageId}",
                    )
                    return@coroutineScope
                }
                if (!targetDecision.autoApply) {
                    val previous = activeCardTarget
                    activeCardTarget = null
                    try {
                        val newMessageId = post(
                            fromMe = false,
                            kind = "text",
                            payload = ChatCodec.escMap(
                                mapOf("text" to textForProvenance),
                            ),
                            targetScope = scopeForPost,
                            allowCard = false,
                            provenanceSource = trustedSource,
                            provenanceSourceText = sourceBody,
                            revision = true,
                            explicitTargetChange = explicitTargetChange,
                        )
                        if (newMessageId == null ||
                            !rewriteProvenanceStored(
                                messageId = newMessageId,
                                expectedText = textForProvenance,
                                expectedTargetKey = null,
                                expectedScope = scopeForPost,
                                source = trustedSource,
                            )
                        ) {
                            postText(
                                "Não consegui persistir a proveniência do texto revisado; " +
                                    "ele não será copiado nem inserido."
                            )
                            android.util.Log.w(
                                "Mentor",
                                "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                                    "status=PROVENANCE_NOT_STORED_TEXT|source=${source.messageId}",
                            )
                        }
                    } finally {
                        activeCardTarget = previous
                    }
                    android.util.Log.i(
                        "Mentor",
                        "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                            "status=COMPLETED_TEXT_ONLY|scope=${targetDecision.scope}|" +
                            "source=${source.messageId}|" +
                            "reduction=${reductionPercent ?: "—"}|" +
                            "words=${deliveryValidation.wordCount}|target=${prompts.targetWords}|" +
                            "model=${res.meta.model}|ms=${res.meta.durationMs}|" +
                            "totalMs=${System.currentTimeMillis() - started}",
                    )
                    return@coroutineScope
                }
                val label = buildString {
                    append("Versão revisada")
                    if (reductionPercent != null) append(" (−$reductionPercent%)")
                    if (hasDevelopedSubpoints) {
                        append(" do corpo (subpontos preservados)")
                    }
                    append(":")
                }
                val previous = activeCardTarget
                activeCardTarget = cardTarget
                try {
                    val newMessageId = post(
                        fromMe = false,
                        kind = "text",
                        payload = ChatCodec.escMap(
                            mapOf(
                                "text" to "$label\n" +
                                    "<texto-do-card>$delivered</texto-do-card>",
                            )
                        ),
                        targetScope = scopeForPost,
                        cardOrigin = CardOrigin.TRANSFORM,
                        cardSuggestedAction = CardSuggestedAction.REPLACE,
                        provenanceSource = trustedSource,
                        provenanceSourceText = sourceBody,
                        revision = true,
                        explicitTargetChange = explicitTargetChange,
                    )
                    if (newMessageId == null ||
                        !rewriteProvenanceStored(
                            messageId = newMessageId,
                            expectedText = delivered,
                            expectedTargetKey = currentTargetKey,
                            expectedScope = scopeForPost,
                            source = trustedSource,
                        )
                    ) {
                        postText(
                            "Não consegui persistir a proveniência do card; " +
                                "ele não será aplicável."
                        )
                        android.util.Log.w(
                            "Mentor",
                            "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                                "status=PROVENANCE_NOT_STORED|source=${source.messageId}",
                        )
                    }
                } finally {
                    activeCardTarget = previous
                }
                android.util.Log.i(
                    "Mentor",
                    "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                        "status=COMPLETED|source=${source.messageId}|" +
                        "reduction=${reductionPercent ?: "—"}|" +
                        "words=${deliveryValidation.wordCount}|target=${prompts.targetWords}|" +
                        "model=${res.meta.model}|ms=${res.meta.durationMs}|" +
                        "in=${res.meta.usage?.inputTokens}|out=${res.meta.usage?.outputTokens}|" +
                        "totalMs=${System.currentTimeMillis() - started}",
                )
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                val code = (e as? ProviderError)?.code?.name ?: e.javaClass.simpleName
                android.util.Log.w(
                    "Mentor",
                    "rewrite|section=$targetId|point=${deterministic.pointNumber}|" +
                        "status=FAILED|code=$code|ms=${System.currentTimeMillis() - started}",
                )
                postText(friendlyChatError(e))
            }
        }
    }

    // ---------- 1B: revisão qualitativa (DeepSeek Flash) ----------

    /** Marca análises PENDING antigas como interrompidas ao abrir a nota. */
    private suspend fun cleanupPendingQualityReviews(nid: String) {
        val now = System.currentTimeMillis()
        db.chatDao().all(nid)
            .filter { it.kind == "review" && it.isActive }
            .forEach { entity ->
                val report = PointReviewCodec.decode(
                    ChatCodec.unescMap(entity.payload)["report"].orEmpty()
                ) ?: return@forEach
                if (report.qualityStatus != PointQualityStatus.PENDING) return@forEach
                val startedAt = report.qualityStartedAt
                if (startedAt != null && now - startedAt < 120_000) return@forEach
                updateReviewReport(
                    entity.id,
                    report.copy(
                        qualityStatus = PointQualityStatus.STALE,
                        qualityError = "A análise qualitativa foi interrompida; reanalise.",
                        qualityStartedAt = null,
                    ),
                )
            }
    }

    private fun launchQualityReview(
        nid: String,
        target: SpeechSection,
        section: NoteSectionSnapshot,
        s34: S34Document?,
        s34Section: S34Section?,
        deterministic: PointReviewReport,
        sourceCounts: DiagnosisSourceCounts,
        messageId: String,
        remote: ProviderFactory.RemoteConfig,
        expectedTextHash: String,
        nextPointTitle: String?,
    ) {
        viewModelScope.launch {
            val started = System.currentTimeMillis()
            val context = PointReviewQualityContext(
                pointNumber = deterministic.pointNumber,
                title = deterministic.title,
                minutes = deterministic.minutes,
                noteTitle = _noteTitle.value.ifBlank { db.noteDao().get(nid)?.title },
                s34Objective = s34?.objective,
                s34Section = s34Section,
                section = section,
                deterministic = deterministic,
                sourceCounts = sourceCounts,
                nextPointTitle = nextPointTitle,
            )
            val prompts = buildPointReviewQualityPrompts(context)
            val allowedKeys = allowedPublicationKeys(s34Section, prompts.evidenceText)
            try {
                val provider = providerSource.createFor(
                    remote.copy(model = DeepSeekProvider.MODEL_FLASH),
                    app,
                )
                val res = provider.generate(
                    LlmRequest(
                        text = "",
                        action = LlmAction.CHAT,
                        message = "",
                        responseFormat = ResponseFormat.JSON_SCHEMA,
                        jsonSchema = POINT_REVIEW_QUALITY_SCHEMA,
                        maxOutputTokens = 1_200,
                        maxOutputTokensCap = 1_600,
                        timeoutMs = 15_000,
                        maxAttempts = 1,
                        customSystemPrompt = prompts.system,
                        customUserPrompt = prompts.user,
                        silentProgress = true,
                    )
                )
                val quality = PointReviewQualityParser.parse(
                    raw = res.text,
                    evidenceText = prompts.evidenceText,
                    allowedPublicationKeys = allowedKeys,
                )
                if (quality == null) {
                    val applied = applyQualityUpdate(nid, messageId, expectedTextHash, target.id) { current ->
                        current.copy(
                            qualityStatus = PointQualityStatus.FAILED,
                            qualityError = "A revisão qualitativa não passou na validação; " +
                                "mantive a análise estrutural.",
                            qualityStartedAt = null,
                        )
                    }
                    android.util.Log.w(
                        "Mentor",
                        "quality|section=${target.id}|point=${deterministic.pointNumber}|" +
                            "status=INVALID|applied=$applied|model=${res.meta.model}|" +
                            "ms=${res.meta.durationMs}|in=${res.meta.usage?.inputTokens}|" +
                            "out=${res.meta.usage?.outputTokens}",
                    )
                    return@launch
                }
                val enriched = quality.copy(
                    model = res.meta.model,
                    durationMs = res.meta.durationMs,
                    inputTokens = res.meta.usage?.inputTokens,
                    outputTokens = res.meta.usage?.outputTokens,
                    textTruncated = prompts.textTruncated,
                )
                val applied = applyQualityUpdate(nid, messageId, expectedTextHash, target.id) { current ->
                    current.copy(
                        quality = enriched,
                        qualityStatus = PointQualityStatus.COMPLETED,
                        qualityError = null,
                        qualityStartedAt = null,
                    )
                }
                android.util.Log.i(
                    "Mentor",
                    "quality|section=${target.id}|point=${deterministic.pointNumber}|" +
                        "status=${if (applied) "COMPLETED" else "COMPLETED_DISCARDED"}|" +
                        "model=${res.meta.model}|" +
                        "ms=${res.meta.durationMs}|in=${res.meta.usage?.inputTokens}|" +
                        "out=${res.meta.usage?.outputTokens}|" +
                        "positives=${enriched.positives.size}|" +
                        "improvements=${enriched.improvements.size}|" +
                        "truncated=${enriched.textTruncated}|" +
                        "totalMs=${System.currentTimeMillis() - started}",
                )
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                val message = qualityFailureMessage(e)
                val applied = applyQualityUpdate(nid, messageId, expectedTextHash, target.id) { current ->
                    current.copy(
                        qualityStatus = PointQualityStatus.FAILED,
                        qualityError = message,
                        qualityStartedAt = null,
                    )
                }
                val code = (e as? ProviderError)?.code?.name ?: e.javaClass.simpleName
                android.util.Log.w(
                    "Mentor",
                    "quality|section=${target.id}|point=${deterministic.pointNumber}|" +
                        "status=FAILED|applied=$applied|code=$code|" +
                        "ms=${System.currentTimeMillis() - started}",
                )
            }
        }
    }

    /**
     * Atualiza o MESMO card de revisão, nunca cria outro. Só aplica se a
     * mensagem continua ativa, o status é PENDING e o texto não mudou.
     */
    private suspend fun applyQualityUpdate(
        nid: String,
        messageId: String,
        expectedTextHash: String,
        sectionId: String,
        transform: (PointReviewReport) -> PointReviewReport,
    ): Boolean {
        val entity = db.chatDao().all(nid).firstOrNull { it.id == messageId } ?: return false
        val current = PointReviewCodec.decode(
            ChatCodec.unescMap(entity.payload)["report"].orEmpty()
        ) ?: return false
        val liveHash = currentPointTextHash(nid, sectionId)
        if (!shouldApplyPointQuality(
                status = current.qualityStatus,
                expectedTextHash = expectedTextHash,
                liveTextHash = liveHash,
                messageActive = entity.isActive,
            )
        ) {
            if (entity.isActive && current.qualityStatus == PointQualityStatus.PENDING) {
                val stale = current.copy(
                    qualityStatus = PointQualityStatus.STALE,
                    qualityError = if (liveHash == null) {
                        "O ponto não está mais disponível; reanalise."
                    } else {
                        "O texto mudou durante a análise; reanalise."
                    },
                    qualityStartedAt = null,
                )
                updateReviewReport(messageId, stale)
            }
            return false
        }
        updateReviewReport(messageId, transform(current))
        return true
    }

    private suspend fun currentPointTextHash(nid: String, sectionId: String): String? {
        val section = db.speechSectionDao().get(sectionId)?.toDomain() ?: return null
        val subs = db.subPointDao().forSection(sectionId).map { it.toDomain() }
        val snapshot = OutlineDiagnosisInputBuilder.build(
            s34 = null,
            noteTitle = null,
            sections = listOf(section),
            subPointsBySection = mapOf(sectionId to subs),
            sourceCounts = DiagnosisSourceCounts.NONE,
        ).sections.firstOrNull() ?: return null
        return pointReviewTextHash(snapshot)
    }

    private suspend fun updateReviewReport(messageId: String, report: PointReviewReport) {
        val payload = ChatCodec.escMap(
            mapOf(
                "report" to PointReviewCodec.encode(report),
                "text" to report.reading,
                "origin" to MessageOrigin.LOCAL.name,
            )
        )
        db.chatDao().updateMessagePayload(messageId, payload)
    }

    /**
     * Só filtra menções: a chave autoriza citar a referência, mas NÃO
     * significa que o conteúdo da publicação foi consultado/verificado.
     */
    private fun allowedPublicationKeys(s34: S34Section?, text: String): Set<String> =
        (s34?.references.orEmpty().map { it.rawText } + text)
            .flatMap { RefDetector.detect(it) }
            .map { it.editionKey }
            .toSet()

    private fun qualityFailureMessage(e: Exception): String {
        val code = (e as? ProviderError)?.code
        return when (code) {
            ProviderErrorCode.AUTHENTICATION ->
                "A chave de IA não foi aceita; mantive a análise estrutural."
            ProviderErrorCode.TIMEOUT ->
                "A revisão qualitativa demorou demais; mantive a análise estrutural."
            ProviderErrorCode.NETWORK,
            ProviderErrorCode.UNAVAILABLE ->
                "Não consegui conectar ao modelo agora; mantive a análise estrutural."
            ProviderErrorCode.RATE_LIMIT ->
                "Limite do modelo atingido; tente reanalisar em instantes."
            ProviderErrorCode.INVALID_RESPONSE,
            ProviderErrorCode.INVALID_REQUEST ->
                "A revisão qualitativa não veio em formato válido; mantive a análise estrutural."
            ProviderErrorCode.CANCELLED ->
                "A revisão qualitativa foi interrompida; reanalise quando quiser."
            else ->
                "Não foi possível concluir a revisão qualitativa agora; " +
                    "mantive a análise estrutural."
        }
    }

    /**
     * Inventário de fontes do diagnóstico. O cálculo completo (conteúdo por
     * ref) é caro; cacheia e o chat pré-computa ao abrir.
     */
    private suspend fun diagnosisSources(nid: String): NoteSources {
        val outlineRefs = outlines.get(nid)?.refsJson.orEmpty()
        val signature = diagnosisSourcesSignature(outlineRefs)
        diagnosisSourcesCache?.takeIf { it.first == signature }?.let { return it.second }
        return diagnosisSourcesMutex.withLock {
            diagnosisSourcesCache?.takeIf { it.first == signature }?.let {
                return@withLock it.second
            }
            val sources = withContext(Dispatchers.Default) {
                repo.noteSources(
                    noteId = nid,
                    outlineRefsJson = outlineRefs,
                    noteText = _noteText.value,
                    noteTitle = _noteTitle.value,
                )
            }
            diagnosisSourcesCache = signature to sources
            sources
        }
    }

    private suspend fun diagnosisSourcesSignature(outlineRefs: String): String {
        val attachments = db.attachmentDao().all()
        return buildString {
            append(_noteText.value.hashCode()).append('|')
            append(outlineRefs.hashCode()).append('|')
            attachments.forEach { attachment ->
                append(attachment.id).append(':')
                    .append(attachment.status).append(':')
                    .append(attachment.indexed).append(';')
            }
        }
    }

    /** Pré-computa em background; o comando só espera se ainda estiver frio. */
    private fun prefetchDiagnosisSources() {
        val nid = noteId ?: return
        viewModelScope.launch {
            runCatching { diagnosisSources(nid) }
        }
    }

    /** Resolve "Ponto 2"/"Tópico 2"/introdução/conclusão contra a nota real. */
    private fun resolveNavSection(
        action: ChatNavAction.Section,
    ): Pair<SpeechSection, Int>? {
        val all = _guideSections.value
        if (all.isEmpty()) return null
        val pool = when {
            action.role != null -> all.filter { it.role == action.role }
            action.byTopic -> all
            else -> all.filter { it.role == SectionRole.BODY }
        }
        val number = (action.number ?: 1).coerceAtLeast(1)
        val section = pool.getOrNull(number - 1) ?: return null
        val index = all.indexOfFirst { it.id == section.id }
        if (index < 0) return null
        return section to index
    }

    private fun navSectionMissingMessage(action: ChatNavAction.Section): String {
        val all = _guideSections.value
        val pool = when {
            action.role != null -> all.filter { it.role == action.role }
            action.byTopic -> all
            else -> all.filter { it.role == SectionRole.BODY }
        }
        val noun = when {
            action.role == SectionRole.INTRO -> "a introdução"
            action.role == SectionRole.CONCLUSION -> "a conclusão"
            action.byTopic -> "o tópico ${action.number ?: 1}"
            else -> "o ponto ${action.number ?: 1}"
        }
        if (pool.isEmpty()) return "Não encontrei $noun nesta nota."
        val singular = if (action.byTopic || action.role != null) "seção" else "ponto"
        val plural = if (singular == "seção") "seções" else "pontos"
        val count = if (pool.size == 1) singular else plural
        return "Não encontrei $noun — esta nota tem ${pool.size} $count."
    }

    private fun sectionShortTitleFor(section: SpeechSection): String {
        val body = _guideSections.value.filter { it.role == SectionRole.BODY }
        return com.bettertalker.app.data.copilot.sectionShortTitle(section, body).lowercase()
    }

    /** Monta a sugestão de próximo passo a partir das seções e da prática. */
    private suspend fun suggestNextStepNow() {
        val sections = _guideSections.value
        val nid = noteId
        val note = nid?.let { db.noteDao().get(it) }
        val subPointsBySection = if (sections.isEmpty()) {
            emptyMap()
        } else {
            db.subPointDao().forSections(sections.map { it.id })
                .map { it.toDomain() }
                .groupBy { it.sectionId }
        }
        val practice = nid?.let {
            buildPracticeSnapshot(
                noteId = it,
                note = note,
                sections = sections,
                subPointsBySection = subPointsBySection,
                trainPrepRaw = settings.trainPrep(it),
                presentSessionRaw = settings.presentSession(it),
            )
        }
        val suggestion = nextStepSuggestion(
            sections = sections,
            focusedSectionId = _chatScope.value,
            practice = practice,
        )
        if (suggestion == null) {
            postText(
                "Esta nota ainda não tem seções. Abra o editor e crie a estrutura.",
                MessageOrigin.LOCAL,
            )
            return
        }
        _nextStepSuggestion.value = suggestion
        // P9 — origem volátil: sem estes metadados a sugestão não é referente.
        lastSuggestionNoteId = nid
        lastSuggestionScopeId = _chatScope.value
        postText("Próximo passo: ${suggestion.label.lowercase()}.", MessageOrigin.LOCAL)
    }

    /**
     * Aprova a seção em foco (mesmo efeito do toggle do editor: mesma
     * coluna, via DAO — o editor observa o banco e reflete sozinho).
     */
    fun approveCurrentSection() = viewModelScope.launch {
        approveCurrentSectionNow()
    }

    private suspend fun approveCurrentSectionNow(): Boolean {
        val sid = _chatScope.value
        if (sid == null) {
            postText(GUIDE_NO_FOCUS_MESSAGE)
            return true
        }
        val sec = db.speechSectionDao().get(sid) ?: return true
        if (sec.approvedAt == null) {
            db.speechSectionDao().upsert(
                sec.copy(approvedAt = System.currentTimeMillis(), updatedAt = System.currentTimeMillis())
            )
            postText("Tópico aprovado ✓ — diga “próximo” para avançar.")
        } else {
            postText("Este tópico já está aprovado — diga “próximo” para avançar.")
        }
        return true
    }

    /**
     * Comandos do modo guiado seção-a-seção (qualquer provider — roda antes
     * do split remoto/local). Com o guia legado ativo, devolve false para
     * (o guia legado foi removido no cleanup; só a barra/atalhos contam).
     *
     * Sem seção em foco, só "aprovar" é interceptado (comando inequívoco);
     * navegação fica restrita à conversa de um tópico — evita falso
     * positivo em mensagens naturais ("qual o próximo passo?").
     */
    private suspend fun resolveSectionNav(text: String): Boolean {
        if (_chatScope.value == null) {
            // #10c: em Discurso inteiro, navegação pede o escopo de tópico.
            if (_focusMode.value == FocusMode.WHOLE &&
                (isNextCommand(text) || isPrevCommand(text))
            ) {
                postText(FOCUS_WHOLE_NAV_NOTICE)
                return true
            }
            if (isApproveCommand(text)) return approveCurrentSectionNow()
            return false
        }
        if (isNextCommand(text)) return navigateSection(GuideNavDirection.NEXT)
        if (isPrevCommand(text)) return navigateSection(GuideNavDirection.PREV)
        if (isApproveCommand(text)) return approveCurrentSectionNow()
        return false
    }

    /** T4: nome do tópico em foco (confirmação da inserção no chat). */
    private val _topicName = MutableStateFlow<String?>(null)
    val topicName: StateFlow<String?> = _topicName.asStateFlow()

    /** T5: destinos do seletor de inserção (tópicos da nota). */
    private val _insertDestinations = MutableStateFlow<List<InsertDestination>>(emptyList())
    val insertDestinations: StateFlow<List<InsertDestination>> = _insertDestinations.asStateFlow()

    private suspend fun refreshInsertDestinations() {
        val nid = noteId ?: return
        _insertDestinations.value = topicDestinations(db.speechSectionDao().forNote(nid))
    }

    /**
     * Resolve o rótulo legível do alvo via DAOs (sem depender do editor).
     * Null se os ids não existirem mais.
     */
    private suspend fun resolveConversationLabel(ctx: ChatContext): String? {
        val sectionId = ctx.sectionId ?: return null
        val section = db.speechSectionDao().get(sectionId) ?: return null
        val role = roleLabel(section.role)
        val subPointId = ctx.subPointId
        return if (subPointId != null) {
            val subPoints = db.subPointDao().forSection(sectionId)
            val subIndex = subPoints.indexOfFirst { it.id == subPointId }
            if (subIndex < 0) return null
            "Conversando sobre: Seção ${section.order + 1} · Sub-ponto ${subIndex + 1}"
        } else {
            "Conversando sobre: Seção ${section.order + 1} ($role)"
        }
    }

    /**
     * Relê a prontidão (após importar esboço, baixar bases, etc.).
     * Se o estado voltou a incompleto, o banner reaparece.
     */
    suspend fun refreshReadiness() {
        val nid = noteId ?: return
        val fresh = repo.readNoteReadiness(
            noteId = nid,
            hasSections = db.speechSectionDao().forNote(nid).isNotEmpty(),
            outlineRefsJson = outlines.get(nid)?.refsJson.orEmpty(),
            noteTitle = _noteTitle.value,
        )
        if (fresh != _readiness.value) _setupBannerDismissed.value = false
        _readiness.value = fresh
    }

    fun dismissSetupBanner() { _setupBannerDismissed.value = true }

    /** Atalhos da F15 — todos entram pelo mesmo `send()`. */
    val quickActions = QUICK_ACTIONS

    /** Dispensa o erro e devolve o composer. */
    fun dismissError() {
        _runState.value = ChatRunState.Idle
        if (_activeTurn.value?.isTerminal == true) {
            _activeTurn.value = null
            resetLocalProgress()
        }
    }

    /** M1.1 — "Fechar" no turno cancelado persistido (soft delete). */
    fun dismissCancelled(messageId: String) = viewModelScope.launch {
        db.chatDao().deactivateMessage(messageId)
        if (_activeTurn.value?.finalMessageId == messageId) {
            _activeTurn.value = null
            resetLocalProgress()
        }
    }

    /**
     * #26-fix-c (D2): reenvia o turno SEM duplicar a pergunta — desativa a
     * resposta anterior (se houver) e refaz a geração com a última pergunta
     * ativa. Mesmo caminho do "Regenerar resposta".
     */
    fun retry() {
        dismissError()
        regenerateLastResponse()
    }

    /**
     * #26-fix-c (DeepSeek Web): regenera a última resposta — a resposta
     * ativa mais recente é DESATIVADA (soft delete) e o turno é refeito com
     * a última pergunta ativa, sem reenviá-la ao banco.
     */
    fun regenerateLastResponse() = viewModelScope.launch {
        val nid = noteId ?: return@launch
        if (_chatBusy.value) return@launch
        // M1.1: se o usuário tocou "Tentar novamente" logo após o stop, espera
        // a gravação do CANCELLED terminar antes de montar o histórico.
        cancelledPersistJob?.join()
        cancelledPersistJob = null
        val active = db.chatDao().all(nid)
        val lastUser = active.lastOrNull { it.fromMe } ?: return@launch
        val lastAssistant = active.lastOrNull { !it.fromMe }
        val keepCancelled = lastAssistant?.let {
            ChatCodec.unescMap(it.payload)["cancelled"] == "1"
        } == true
        if (!keepCancelled) {
            lastAssistant?.let { db.chatDao().deactivateMessage(it.id) }
        }
        val text = ChatCodec.unescMap(lastUser.payload)["text"].orEmpty()
        if (text.isBlank()) return@launch
        lastUserMessage = text
        send(
            text,
            postUserMessage = false,
            historyOverride = historyForResend(conversationTurnsScoped()),
        )
    }

    /**
     * #26-fix-c (DeepSeek Web): edita a pergunta e refaz o turno — a pergunta
     * e TUDO que veio depois no MESMO FIO são desativados (soft delete) e
     * uma nova mensagem com [newText] entra no lugar, disparando a geração.
     * O histórico anterior à pergunta editada fica intacto.
     */
    fun editUserMessage(messageId: String, createdAt: Long, newText: String) = viewModelScope.launch {
        val nid = noteId ?: return@launch
        if (_chatBusy.value) return@launch
        // Guarda: só edita pergunta ATIVA do usuário neste fio.
        val ok = db.chatDao().all(nid).any {
            it.id == messageId && it.fromMe && it.createdAt == createdAt
        }
        if (!ok) return@launch
        val text = validateOutgoingMessage(newText) ?: return@launch
        db.chatDao().deactivateMessagesFrom(nid, createdAt)
        lastUserMessage = text
        send(text, postUserMessage = true, historyOverride = null)
    }

    /**
     * #ui-polish (Continuar gerando): estende a MESMA resposta truncada —
     * o trecho novo é anexado ao payload da mensagem (sem criar bolha nova)
     * e o marcador "[...]" é removido. Usa o histórico ativo como contexto
     * e a mesma instrução de continuação (pura/testável).
     */
    fun continueGeneration(messageId: String) {
        val nid = noteId ?: return
        if (_chatBusy.value) return
        // #23-fix-c (G1): mesmo contrato do send (escopo + job/stop).
        turnScope = _chatScope.value
        currentGenerationJob = viewModelScope.launch {
            _chatBusy.value = true
            // #streaming-fix: o parcial da resposta anterior não vaza.
            resetLocalProgress()
            _runState.value = ChatRunState.Sending
            try {
                val target = db.chatDao().all(nid)
                    .firstOrNull {
                        it.id == messageId && !it.fromMe && it.kind == "text" &&
                            !ChatCodec.unescMap(it.payload).isCancelledTurn()
                    }
                    ?: return@launch
                // C1: o orçamento do "Continuar" olha para o que FALTA da meta,
                // não para o tamanho da resposta anterior. A meta é persistida
                // no payload quando a resposta veio de texto longo.
                val oldMap = ChatCodec.unescMap(target.payload)
                val existingText = oldMap["text"].orEmpty()
                // P5 — proveniência e elegibilidade ANTES do provider: fonte
                // rejeitada, vínculo inválido ou texto não fundamentado não
                // gastam chamada e não criam autoridade nova.
                val bound = DeliveryProvenance.fromPayload(oldMap)
                    ?.takeIf { it.messageId == target.id && it.noteId == nid }
                val originalGate = bound?.let {
                    ContentEligibilityGate.forFinalAnswer(
                        existingText, it.corpus, it.questionRefs,
                    )
                }
                if (bound == null || bound.rejected || !bound.binds(existingText) ||
                    originalGate?.allowed != true
                ) {
                    postText(
                        if (bound?.rejected == true) {
                            "Fonte rejeitada; não é possível continuar esta resposta."
                        } else {
                            "Não há proveniência válida para continuar esta resposta."
                        },
                    )
                    return@launch
                }
                val expectedPayload = target.payload
                val expectedText = existingText
                val continueBudget = OutputBudget.continueGeneration(
                    currentText = existingText,
                    targetWords = oldMap["targetWords"]?.toIntOrNull(),
                    targetTurns = oldMap["targetTurns"]?.toIntOrNull(),
                )
                val remote = providerSource.resolveRemote(settings, app)
                if (!providerSource.useRemoteRoute(remote)) {
                    postText("Configure a chave de IA na tela Modelo IA para gerar esta parte.")
                    return@launch
                }
                val provider = providerSource.createFor(
                    remote, app, thinkingEffortFor(_thinkingMode.value)
                )
                val history = conversationTurnsScoped()
                // #streaming-fix: entra em Generating ANTES do provider — antes
                // o parcial era emitido com runState ainda Sending e não
                // aparecia na tela (a resposta só "surgia" no fim).
                _runState.value = ChatRunState.Generating
                val res = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                    provider.generate(
                        com.bettertalker.app.data.llm.LlmRequest(
                            text = "",
                            action = com.bettertalker.app.data.llm.LlmAction.CHAT,
                            message = CONTINUE_INSTRUCTION,
                            history = history,
                            isFirstMessage = false,
                            maxOutputTokens = continueBudget,
                            maxOutputTokensCap = OutputBudget.MAX,
                        )
                    )
                }
                val cont = truncateIfCut(res.text, res.meta.finishReason)
                val continueTruncated =
                    res.meta.finishReason == "length" || cont != res.text
                android.util.Log.i(
                    "CopilotLLM",
                    generationTelemetry(
                        route = "continue",
                        text = cont,
                        budget = res.meta.budget,
                        finishReason = res.meta.finishReason,
                        truncated = continueTruncated,
                        thinking = res.meta.thinking,
                        attempts = res.meta.attempts,
                        retries = res.meta.retries,
                    ).line(),
                )
                if (cont.isBlank()) {
                    postText("Não consegui continuar a resposta agora. Tente novamente.")
                    return@launch
                }
                // P5 — relê o estado persistido após a chamada: edição,
                // exclusão ou invalidação concorrente impedem a atualização.
                val current = db.chatDao().get(target.id)
                val currentMap = current?.let { ChatCodec.unescMap(it.payload) }
                if (current == null || !current.isActive || current.noteId != nid ||
                    current.payload != expectedPayload ||
                    currentMap?.get("text").orEmpty() != expectedText ||
                    bound.stillValidAfterProvider(bound, currentMap.orEmpty(), expectedText) == null
                ) {
                    postText("A mensagem mudou durante a geração; continuação não aplicada.")
                    return@launch
                }
                val contGate = ContentEligibilityGate.forFinalAnswer(
                    cont, bound.corpus, bound.questionRefs,
                )
                if (!contGate.allowed) {
                    postText("Não foi possível continuar: o trecho não tem fonte verificável.")
                    return@launch
                }
                val merged = mergeContinuation(existingText, contGate.text)
                val mergedGate = ContentEligibilityGate.forFinalAnswer(
                    merged, bound.corpus, bound.questionRefs,
                )
                val updated = bound.continueFrom(
                    existingText, merged, System.currentTimeMillis(),
                )
                if (!mergedGate.allowed || updated == null) {
                    postText("Continuação rejeitada: o conteúdo final não foi validado.")
                    return@launch
                }
                val newMap = oldMap.toMutableMap().apply {
                    put("text", merged)
                    if (continueTruncated) put("truncated", "1") else remove("truncated")
                    putAll(updated.toPayload())
                }
                val written = db.chatDao().updateMessagePayloadIfUnchanged(
                    target.id, expectedPayload, ChatCodec.escMap(newMap),
                )
                if (written != 1) {
                    postText("A mensagem mudou durante a geração; continuação não aplicada.")
                    return@launch
                }
                deliveryProvenance[target.id] = updated
                // #streaming-fix: a bolha existente já recebeu o texto novo.
                com.bettertalker.app.data.llm.LocalProgress.clearPartial()
            } catch (e: kotlinx.coroutines.CancellationException) {
                _runState.value = ChatRunState.Cancelled()
                throw e
            } catch (e: Exception) {
                postText(friendlyChatError(e))
            } finally {
                turnScope = null
                currentGenerationJob = null
                _chatBusy.value = false
                if (_runState.value is ChatRunState.Sending ||
                    _runState.value is ChatRunState.Generating
                ) {
                    _runState.value = ChatRunState.Success
                }
            }
        }
    }

    val messages = if (noteId != null) {
        // Card-first: o status do card depende do conteúdo ATUAL do alvo.
        // Observar as seções/nota faz o card virar STALE na hora em que o
        // usuário edita o texto, sem esperar uma nova mensagem no chat.
        val targetChanges = combine(
            db.speechSectionDao().observeForNote(noteId),
            db.noteDao().observeById(noteId),
        ) { _, _ -> Unit }
        // 3.4: um fio por NOTA. O foco (sectionId) é metadado do turno e
        // muda apenas o prompt/alvo; trocar de tópico nunca troca a lista.
        db.chatDao().observe(noteId)
            .onStart { _scopeLoading.value = true }
            .onEach { list ->
                _scopeLoading.value = false
                hydrateDeliveryProvenance(list)
            }
            .combine(targetChanges) { list, _ -> list }
            .map { list ->
            val items = list.map { e ->
                when (e.kind) {
                    "ideas" -> {
                        val m = ChatCodec.unescMap(e.payload)
                        ChatItem(e.id, e.fromMe, e.kind,
                            section = m["section"].orEmpty(),
                            sectionId = e.sectionId,
                            cards = ChatCodec.cardsFromJson(m["cards"].orEmpty()),
                            origin = messageOriginOf(m), createdAt = e.createdAt)
                    }
                    "refs" -> {
                        val m = ChatCodec.unescMap(e.payload)
                        ChatItem(e.id, e.fromMe, e.kind, text = m["title"].orEmpty(),
                            sectionId = e.sectionId,
                            detectedJson = m["detected"].orEmpty(),
                            origin = messageOriginOf(m), createdAt = e.createdAt)
                    }
                    "bases" -> {
                        val m = ChatCodec.unescMap(e.payload)
                        ChatItem(e.id, e.fromMe, e.kind, text = m["text"].orEmpty(),
                            sectionId = e.sectionId,
                            slots = m["slots"].orEmpty().split(",").filter { it.isNotBlank() },
                            origin = messageOriginOf(m), createdAt = e.createdAt)
                    }
                    "sections" -> {
                        val m = ChatCodec.unescMap(e.payload)
                        ChatItem(e.id, e.fromMe, e.kind, text = m["title"].orEmpty(),
                            sectionId = e.sectionId,
                            secItems = ChatCodec.sectionsFromJson(m["items"].orEmpty()),
                            origin = messageOriginOf(m), createdAt = e.createdAt)
                    }
                    "draft" -> {
                        val (title, items) = ChatCodec.draftFromJson(e.payload)
                        ChatItem(e.id, e.fromMe, e.kind, draftTitle = title,
                            sectionId = e.sectionId,
                            draftItems = items, createdAt = e.createdAt)
                    }
                    "diagnosis" -> {
                        val m = ChatCodec.unescMap(e.payload)
                        diagnosisChatItem(
                            id = e.id,
                            fromMe = e.fromMe,
                            payload = e.payload,
                            sectionId = e.sectionId,
                            origin = messageOriginOf(m),
                            createdAt = e.createdAt,
                        )
                    }
                    "coaching" -> {
                        val m = ChatCodec.unescMap(e.payload)
                        pointCoachingChatItem(
                            id = e.id,
                            fromMe = e.fromMe,
                            payload = e.payload,
                            sectionId = e.sectionId,
                            origin = messageOriginOf(m),
                            createdAt = e.createdAt,
                        )
                    }
                    "review" -> {
                        val m = ChatCodec.unescMap(e.payload)
                        pointReviewChatItem(
                            id = e.id,
                            fromMe = e.fromMe,
                            payload = e.payload,
                            sectionId = e.sectionId,
                            origin = messageOriginOf(m),
                            createdAt = e.createdAt,
                        )
                    }
                    else -> {
                        val m = ChatCodec.unescMap(e.payload)
                        val cardPayload = CardPayload.fromMap(m)
                        val rawText = m["text"].orEmpty()
                        // Chat antigo pode ter o JSON do outline persistido
                        // como parcial cancelado; exibe mensagem amigável sem
                        // reescrever o banco.
                        val text = if (!e.fromMe && looksLikeOutlineJson(rawText)) {
                            OUTLINE_JSON_CHAT_FALLBACK
                        } else {
                            rawText
                        }
                        ChatItem(e.id, e.fromMe, "text",
                            sectionId = e.sectionId,
                            text = text, origin = messageOriginOf(m),
                            durationMs = m["durationMs"]?.toLongOrNull(),
                            createdAt = e.createdAt,
                            isTruncated = m["truncated"] == "1",
                            turnId = m["turnId"].orEmpty(),
                            reasoningSeconds = m["reasoningSeconds"]?.toIntOrNull() ?: 0,
                            // JSON sanitizado deixa de ser "parcial cancelado"
                            // e vira mensagem normal (sem cursor).
                            cancelled = m["cancelled"] == "1" && text == rawText,
                            cardPayload = cardPayload)
                    }
                }
            }
            resolveCardUi(items)
        }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), emptyList())
    } else {
        MutableStateFlow(emptyList())
    }

    /**
     * Card-first: status é derivado do alvo ATUAL no carregamento.
     * - hash diferente → STALE;
     * - alvo ausente → TARGET_MISSING;
     * - sem alvo → NO_TARGET;
     * - card mais novo no mesmo alvo marca os anteriores como SUPERSEDED.
     * APPLIED/DISMISSED/FAILED são preservados (terminais de exibição).
     */
    private suspend fun resolveCardUi(items: List<ChatItem>): List<ChatItem> {
        val supersededIds = supersededCardMessageIds(
            items.mapNotNull { item -> item.cardPayload?.let { item.id to it } },
        )
        return items.map { item ->
            val card = item.cardPayload ?: return@map item
            var exists = false
            var hash: String? = null
            var empty = false
            when (card.targetKind) {
                CardTargetKind.SECTION -> {
                    val section = card.targetId?.let { db.speechSectionDao().get(it) }
                    exists = section != null
                    hash = section?.let { hashText(it.contentHtml) }
                    empty = section?.contentHtml.isNullOrBlank()
                }
                CardTargetKind.NOTE -> {
                    val note = card.targetId?.let { db.noteDao().get(it) }
                    exists = note != null
                    hash = note?.let { hashText(it.richHtml) }
                    empty = note?.richHtml.isNullOrBlank()
                }
                null -> Unit
            }
            val status = resolveCardStatus(
                payload = card,
                targetExists = exists,
                currentTargetHash = hash,
                superseded = item.id in supersededIds,
            )
            when (status) {
                CardStatus.STALE -> if (cardStateLogged.add("stale:${item.id}")) {
                    CardMetrics.stale("DETECTED")
                }
                CardStatus.TARGET_MISSING -> if (cardStateLogged.add("missing:${item.id}")) {
                    CardMetrics.target("TARGET_MISSING", picked = "NONE")
                }
                CardStatus.SUPERSEDED -> if (cardStateLogged.add("superseded:${item.id}")) {
                    CardMetrics.superseded(card.targetKind?.name ?: "NONE")
                }
                else -> Unit
            }
            item.copy(
                cardPayload = card.copy(status = status),
                cardTargetEmpty = empty,
                cardCanUndo = cardUndo.containsKey(item.id),
            )
        }
    }

    /** #4 (UX S): para a geração em andamento — o send trata o cancelamento
     *  (runState → Cancelled, composer destrava no finally). M1: congela o
     *  parcial/reasoning no item do turno; não apaga o que já foi lido. */
    fun stopGeneration() {
        val turn = _activeTurn.value
        if (turn != null && !turn.isTerminal) {
            val cancelled = turn.cancelled()
            _activeTurn.value = cancelled
            android.util.Log.i(
                "CopilotM1",
                "turn=${turn.turnId} cancelled partial=${cancelled.partialText.length} " +
                    "reasoning=${cancelled.reasoningText.length}",
            )
            val nid = noteId
            val scope = turnScope ?: _chatScope.value
            if (nid != null &&
                (cancelled.partialText.isNotBlank() || cancelled.reasoningText.isNotBlank())
            ) {
                cancelledPersistJob?.cancel()
                cancelledPersistJob = viewModelScope.launch {
                    val messageId = persistCancelledTurn(nid, cancelled, scope)
                    _activeTurn.value = _activeTurn.value?.let {
                        if (it.turnId == cancelled.turnId) {
                            it.copy(finalMessageId = messageId)
                        } else {
                            it
                        }
                    }
                    android.util.Log.i(
                        "CopilotM1",
                        "turn=${cancelled.turnId} cancelled persisted message=$messageId " +
                            "chars=${cancelled.partialText.length}",
                    )
                }
            }
        } else if (turn == null) {
            resetLocalProgress()
        }
        currentGenerationJob?.cancel()
        currentGenerationJob = null
    }

    /** M1.1 — grava o turno cancelado para sobreviver a fechar/reabrir. */
    private suspend fun persistCancelledTurn(
        noteId: String,
        turn: TurnUiState,
        scope: String?,
    ): String {
        // Mesmo se um cancelamento antigo/rota não estruturada deixar o JSON
        // no parcial, ele não é persistido como fala do Copilot.
        val safeTurn = if (looksLikeOutlineJson(turn.partialText)) {
            turn.copy(partialText = OUTLINE_JSON_CHAT_FALLBACK)
        } else {
            turn.copy(
                partialText = SourceFidelityGate.sanitizePartialForDisplay(
                    turn.partialText, activeDeliveryCorpus, activeQuestionRefs,
                ),
            )
        }
        val payload = safeTurn.cancelledPayload().toMutableMap()
        val messageId = newId("msg")
        // P1-B: trecho rejeitado continua visível como parcial seguro, mas
        // nunca vira conteúdo copiável/inserível após o cancelamento.
        // P10.2 — TODA parcial cancelada é inelegível, mesmo quando o gate
        // a considera fundamentada. A decisão não depende só de novas gravações.
        val provenance = DeliveryProvenance.newForMessage(
            messageId = messageId,
            turnId = safeTurn.turnId,
            noteId = noteId,
            scopeId = scope,
            targetKey = null,
            corpus = activeDeliveryCorpus,
            questionRefs = activeQuestionRefs,
            content = safeTurn.partialText,
            boundAt = System.currentTimeMillis(),
            rejected = true,
        )
        payload.putAll(provenance.toPayload())
        messagePayloads[messageId] = payload
        deliveryProvenance[messageId] = provenance
        db.chatDao().put(
            ChatEntity(
                messageId,
                noteId,
                false,
                "text",
                ChatCodec.escMap(payload),
                System.currentTimeMillis(),
                sectionId = scope,
            )
        )
        return messageId
    }

    private suspend fun post(
        fromMe: Boolean,
        kind: String,
        payload: String,
        origin: MessageOrigin = MessageOrigin.COPILOT,
        durationMs: Long? = null,
        /** #ui-polish: resposta cortada por limite de tokens. */
        truncated: Boolean = false,
        // #23-fix-c (G1): escopo do turno (capturado no send) > vivo.
        targetScope: String? = turnScope ?: _chatScope.value,
        /** M1: id estável do turno; só o texto final vira o item do turno. */
        turnId: String? = currentTurnId,
        /** F4 — resposta final local explícita (vincula turnId e fecha o turno). */
        finalResponse: Boolean = false,
        /** Card-first: origem do card (CHAT na geração; TRANSFORM na seleção). */
        cardOrigin: CardOrigin = CardOrigin.CHAT,
        /** Fase 4: reescrita sugere REPLACE; geração sugere APPEND. */
        cardSuggestedAction: CardSuggestedAction = CardSuggestedAction.APPEND,
        /** Fase 4: false = resposta explicativa não vira card. */
        allowCard: Boolean = true,
        /**
         * BETA-TRUST/P2 — proveniência da mensagem-fonte para AI-09/revisão.
         * O texto revisado recebe novo hash; o corpus/refs são os originais.
         */
        provenanceSource: DeliveryProvenance? = null,
        provenanceSourceText: String? = null,
        /** P3 — distingue revisão derivada de geração nova. */
        revision: Boolean = false,
        /** P3 — troca de alvo em revisão exige autorização explícita. */
        explicitTargetChange: Boolean = false,
    ): String? {
        val nid = noteId ?: return null
        // P3 — revisão sem fonte persistida falha fechado: nenhuma mensagem
        // é gravada e nenhum fallback para o corpus vivo do turno.
        if (revision && (fromMe || provenanceSource == null ||
            provenanceSourceText == null || provenanceSourceText.isBlank())
        ) {
            return null
        }
        // Origem embutida no JSON do payload (sem migration; histórico
        // antigo sem a chave decodifica como COPILOT).
        val withOrigin = ChatCodec.unescMap(payload)
            .toMutableMap().also { it["origin"] = origin.name }
        // #17-fix: tempo de resposta do assistente no payload (sem schema).
        if (durationMs != null && durationMs > 0) withOrigin["durationMs"] = durationMs.toString()
        // #ui-polish: flag de corte no payload JSON (sem migration).
        if (truncated) withOrigin["truncated"] = "1"
        // Guarda final: JSON de outline nunca vira resposta de chat.
        if (!fromMe && kind == "text" &&
            looksLikeOutlineJson(withOrigin["text"].orEmpty())
        ) {
            withOrigin["text"] = OUTLINE_JSON_CHAT_FALLBACK
        }
        // M1: a pergunta e a resposta final compartilham o turnId; avisos
        // intermediários não recebem a chave para não colidirem no LazyColumn.
        val effectiveTurnId = MentorContinuityRouting.finalTurnId(
            turnId, fromMe, kind, durationMs, finalResponse,
        )
        if (effectiveTurnId != null) withOrigin["turnId"] = effectiveTurnId
        val reasoningSeconds = if (!fromMe && effectiveTurnId != null) {
            _activeTurn.value?.reasoningSeconds() ?: 0
        } else {
            0
        }
        if (reasoningSeconds > 0) {
            withOrigin["reasoningSeconds"] = reasoningSeconds.toString()
        }
        val messageId = newId("msg")
        val cardText = if (!fromMe && allowCard) {
            extractCardText(withOrigin["text"].orEmpty())
        } else {
            null
        }
        val now = System.currentTimeMillis()
        val targetKey = activeCardTarget?.let { "${it.kind.name}:${it.id}" }
        val generated = !fromMe && (durationMs != null || cardText != null)
        // BETA-PEDAGOGY/P4.1 + BETA-TRUST/P3 — a decisão de handoff é extraída
        // para o contrato puro `RewriteHandoff` e exercitada nas jornadas
        // AI-09. Geração comum segue o fluxo normal; revisão declarada sem
        // vínculo íntegro falha fechado (sem gravar e sem fallback de corpus).
        val handoff = RewriteHandoff.decide(
            RewriteHandoff.Input(
                fromMe = fromMe,
                revision = revision,
                source = provenanceSource,
                sourceText = provenanceSourceText,
                revisedText = cardText ?: withOrigin["text"].orEmpty(),
                messageId = messageId,
                turnId = effectiveTurnId,
                noteId = nid,
                scopeId = targetScope,
                targetKey = targetKey,
                boundAt = now,
                explicitTargetChange = explicitTargetChange,
                currentTurnCorpus = activeDeliveryCorpus,
            )
        )
        if (handoff is RewriteHandoff.Outcome.Rejected) return null
        val storedProvenance = when (handoff) {
            is RewriteHandoff.Outcome.Accepted -> handoff.provenance
            RewriteHandoff.Outcome.NotApplicable -> if (!fromMe && generated) {
                DeliveryProvenance.newForMessage(
                    messageId = messageId,
                    turnId = effectiveTurnId,
                    noteId = nid,
                    scopeId = targetScope,
                    targetKey = targetKey,
                    corpus = activeDeliveryCorpus,
                    questionRefs = activeQuestionRefs,
                    content = cardText ?: withOrigin["text"].orEmpty(),
                    boundAt = now,
                )
            } else {
                null
            }
        }
        // BETA-TRUST/P2: a proveniência é persistida no payload; o mapa é só
        // cache hidratado do banco (copiar/inserir usa o payload após restart).
        if (storedProvenance != null) {
            withOrigin.putAll(storedProvenance.toPayload())
            messagePayloads[messageId] = withOrigin
            deliveryProvenance[messageId] = storedProvenance
        }
        // Card-first: se a resposta tem <texto-do-card>, o alvo capturado na
        // geração vira payload do card. O gate aponta para esta mensagem.
        if (!fromMe && allowCard) {
            if (cardText != null) {
                val target = activeCardTarget
                val card = CardPayload(
                    targetKind = target?.kind,
                    targetId = target?.id,
                    targetLabel = target?.displayLabel,
                    baseHash = target?.baseHash,
                    capturedFrom = target?.capturedFrom,
                    capturedAt = target?.capturedAt,
                    turnId = effectiveTurnId ?: currentTurnId,
                    origin = cardOrigin,
                    summary = capCardSummary(cardText),
                    gateMessageId = messageId,
                    status = if (target == null) CardStatus.NO_TARGET else CardStatus.AVAILABLE,
                    suggestedAction = cardSuggestedAction,
                )
                logCard(messageId, "EMIT", card, cardText.length)
                val full = withOrigin["text"].orEmpty()
                val cardCount = Regex("<texto-do-card>").findAll(full).count()
                CardMetrics.emitted(
                    route = when (cardOrigin) {
                        CardOrigin.TRANSFORM -> "TRANSFORM"
                        CardOrigin.ORATORY -> "ORATORY"
                        else -> "CHAT"
                    },
                    target = card.targetKind?.name ?: "NO_TARGET",
                    source = card.capturedFrom?.name,
                    chars = cardText.length,
                    cards = cardCount,
                )
                if (cardCount > 1) CardMetrics.secondIgnored(cardCount)
                withOrigin.putAll(card.toMap())
            }
        } else if (!fromMe && !allowCard) {
            // Explicação/análise: o modelo pode ter usado o marcador por
            // engano; o conteúdo continua na conversa, sem card acionável.
            withOrigin["text"] = stripInternalTags(withOrigin["text"].orEmpty())
        }
        db.chatDao().put(
            ChatEntity(
                messageId, nid, fromMe, kind, ChatCodec.escMap(withOrigin),
                System.currentTimeMillis(),
                // F2.3: a mensagem pertence ao escopo do turno (G1) — não ao
                // escopo vivo no momento em que a resposta chega.
                sectionId = targetScope,
            )
        )
        if (!fromMe) {
            // M1: o final entra no MESMO item do turno; sem fade de 400 ms e
            // sem parcial duplicado. O parcial é limpo no mesmo frame.
            if (effectiveTurnId != null) {
                _activeTurn.value = _activeTurn.value?.done(
                    messageId = messageId,
                    text = withOrigin["text"].orEmpty(),
                    now = System.currentTimeMillis(),
                )
                android.util.Log.i(
                    "CopilotM1",
                    "turn=$effectiveTurnId done message=$messageId " +
                        "chars=${withOrigin["text"].orEmpty().length}",
                )
                com.bettertalker.app.data.llm.LocalProgress.clearPartial()
            }
        }
        return messageId
    }

    private fun postText(t: String, origin: MessageOrigin = MessageOrigin.COPILOT) = viewModelScope.launch {
        post(false, "text", ChatCodec.escMap(mapOf("text" to t)), origin)
    }

    // T1 (chat minimalista): balão de boas-vindas removido — o chat abre
    // vazio, direto na conversa. O placeholder do composer orienta.

    fun clearChat() = viewModelScope.launch {
        val nid = noteId ?: return@launch
        // 3.4: o fio é único por nota; limpar remove a conversa inteira.
        db.chatDao().clear(nid)
        // T1: o esboço colado vive só na conversa — limpar descarta o modo.
        pasteBuffer = null
        _pasteMode.value = false
        _focusSources.value = null
        _sourcesNeeded.value = null
        pendingSourceGate = null
        activeWaivedRefs = emptyList()
        lastFocusPack = null
        lastFocusStructural = null
        lastFocusQuestion = ""
        _activeTurn.value = null
        _scopeLoading.value = false
        cancelledPersistJob?.cancel()
        cancelledPersistJob = null
        // T1 (chat minimalista): sem balão de boas-vindas após limpar.
    }

    /**
     * 1C.2.2A — carrega a memória persistida para a visão somente leitura.
     * Não altera ledger, abordagem, texto ou prompt.
     */
    private val _decisionMemoryLoadToken = AtomicLong(0)

    fun loadDecisionMemory(force: Boolean = false) {
        val nid = noteId ?: return
        if (!force && _decisionMemoryUi.value.isLoading) return
        val token = _decisionMemoryLoadToken.incrementAndGet()
        _decisionMemoryUi.value = _decisionMemoryUi.value.copy(
            isLoading = true,
            error = null,
        )
        viewModelScope.launch {
            try {
                val decisions = decisionMemory.forNote(nid)
                if (!shouldApplyDecisionMemoryResult(token, _decisionMemoryLoadToken.get(), nid, noteId)) {
                    return@launch
                }
                _decisionMemoryUi.value = buildDecisionMemoryUi(decisions)
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (_: Exception) {
                if (!shouldApplyDecisionMemoryResult(token, _decisionMemoryLoadToken.get(), nid, noteId)) {
                    return@launch
                }
                _decisionMemoryUi.value = DecisionMemoryUiState(
                    error = "Não consegui carregar as decisões agora.",
                )
            }
        }
    }

    /**
     * 1C.2.2B1a — "Parar de lembrar" uma decisão confirmada.
     *
     * Valida nota, pertencimento e elegibilidade (CONFIRMED + ACTIVE) antes
     * de marcar como REMOVED. Preserva o ledger (sem exclusão física) e
     * recarrega a memória. Guard contra toques concorrentes.
     */
    private val removeDecisionInFlight = AtomicBoolean(false)

    fun removeDecision(decisionId: String) {
        val nid = noteId ?: return
        if (decisionId.isBlank()) return
        if (!removeDecisionInFlight.compareAndSet(false, true)) return
        viewModelScope.launch {
            try {
                val result = decisionMemory.removePermanentlyIfEligible(
                    decisionId = decisionId,
                    noteId = nid,
                    now = System.currentTimeMillis(),
                )
                when (result) {
                    is RemoveDecisionResult.Removed -> {
                        loadDecisionMemory(force = true)
                        _decisionMemoryNotice.value =
                            "Decisão removida da memória confirmada do Mentor."
                    }
                    RemoveDecisionResult.NotFound -> {
                        _decisionMemoryNotice.value =
                            "Não encontrei essa decisão. Atualize a lista."
                    }
                    RemoveDecisionResult.Ineligible -> {
                        _decisionMemoryNotice.value =
                            "Esta decisão não pode ser removida."
                    }
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (_: Exception) {
                _decisionMemoryNotice.value =
                    "Não consegui concluir agora. A decisão continua salva."
            } finally {
                removeDecisionInFlight.set(false)
            }
        }
    }

    /**
     * C2.3 — reanalisa as fontes do ponto atual sem criar mensagem. Recoleta
     * refs/status e reusa o último pack/dossiê: a UI atualiza o card de status.
     */
    fun reanalyzeFocusSources() = viewModelScope.launch { reanalyzeFocusSourcesNow() }

    private suspend fun reanalyzeFocusSourcesNow() {
        val nid = noteId ?: return
        val refs = repo.collectNoteRefs(
            noteId = nid,
            noteText = _noteText.value,
            outlineRefsJson = outlines.get(nid)?.refsJson.orEmpty(),
            noteTitle = _noteTitle.value,
        )
        val noteSources = repo.noteSources(
            noteId = nid,
            outlineRefsJson = outlines.get(nid)?.refsJson.orEmpty(),
            noteText = _noteText.value,
            noteTitle = _noteTitle.value,
            refs = refs,
        )
        val cited = repo.citedSources(noteSources)
        _focusSources.value = com.bettertalker.app.data.copilot.FocusSourcesAssembler.assemble(
            refs = refs,
            noteSources = noteSources,
            citedSources = cited.sources,
            pack = lastFocusPack ?: ContextPack(emptyList(), emptyList()),
            dossier = lastDossier,
            question = lastFocusQuestion,
            structural = lastFocusStructural,
        )
    }

    // ---------- Gate determinístico de fontes ----------

    /** "Já baixei": revalida o checklist. Se destravou, retoma a pergunta. */
    fun refreshSourcesNeeded() = viewModelScope.launch {
        refreshSourcesNeededInternal()
    }

    /** Reindexa os anexos das refs bloqueantes (falha de índice). */
    fun reindexSourcesNeeded() = viewModelScope.launch {
        val pending = pendingSourceGate ?: return@launch
        val all = db.attachmentDao().all()
        val ids = pending.refs.mapNotNull { source ->
            source.refStatus?.ref?.let { ref ->
                RefDetector.matchEdition(ref, all, includePending = true)?.id
            }
        }.distinct()
        if (ids.isEmpty()) {
            postText("Não encontrei o arquivo dessas fontes. Abra a Biblioteca e importe a edição.")
            return@launch
        }
        val library = com.bettertalker.app.data.repo.LibraryRepository(app, db)
        ids.forEach { library.reindex(it) }
        postText(
            "Reindexação iniciada (${ids.size} arquivo(s)). " +
                "O card atualiza quando terminar."
        )
        refreshSourcesNeededInternal()
    }

    /**
     * "Continuar sem": registra a ausência no prompt e retoma a pergunta
     * original sem chamar o LLM antes da decisão do usuário.
     */
    fun continueWithoutSources() {
        if (_chatBusy.value) return
        val pending = pendingSourceGate ?: return
        pendingSourceGate = null
        _sourcesNeeded.value = null
        activeWaivedRefs = pending.refs
        send(
            raw = pending.question,
            postUserMessage = false,
            historyOverride = pending.historyBefore,
            waived = pending.refs.map { it.ref }.toSet(),
        )
    }

    private suspend fun refreshSourcesNeededInternal() {
        val pending = pendingSourceGate ?: return
        val nid = noteId ?: return
        val sources = repo.noteSources(
            noteId = nid,
            outlineRefsJson = outlines.get(nid)?.refsJson.orEmpty(),
            noteText = _noteText.value,
            noteTitle = _noteTitle.value,
        )
        when (val decision = SourceGate.decide(pending.question, sources)) {
            is SourceGateDecision.Ask -> {
                pendingSourceGate = pending.copy(refs = decision.refs)
                _sourcesNeeded.value = SourcesNeededUi(
                    question = pending.question,
                    refs = decision.refs,
                )
            }
            is SourceGateDecision.Proceed -> {
                // Fontes ficaram prontas: retoma a pergunta original. Não é
                // "continuar sem" — nada entra como waived no prompt.
                pendingSourceGate = null
                _sourcesNeeded.value = null
                activeWaivedRefs = emptyList()
                send(
                    raw = pending.question,
                    postUserMessage = false,
                    historyOverride = pending.historyBefore,
                    waived = emptySet(),
                )
            }
        }
    }

    /** Resolve refs salvas numa mensagem contra os anexos atuais (p/ renderizar). */
    suspend fun resolveChatRefs(detectedJson: String): List<RefDetector.RefStatus> =
        repo.outlineRefs(detectedJson)

    private suspend fun lastIdeaCards(): List<IdeaCard> {
        val nid = noteId ?: return emptyList()
        val last = db.chatDao().all(nid)
            .lastOrNull { it.kind == "ideas" } ?: return emptyList()
        return ChatCodec.cardsFromJson(ChatCodec.unescMap(last.payload)["cards"].orEmpty())
    }

    /**
     * Dispensa um cartão da mensagem (números exibidos == lista real).
     * Atualiza o payload no banco; mensagem vazia é apagada.
     */
    fun dismissIdeaCard(messageId: String, index: Int) = viewModelScope.launch {
        val nid = noteId ?: return@launch
        val e = db.chatDao().all(nid)
            .firstOrNull { it.id == messageId && it.kind == "ideas" } ?: return@launch
        val m = ChatCodec.unescMap(e.payload)
        val cards = ChatCodec.cardsFromJson(m["cards"].orEmpty()).toMutableList()
        if (index !in cards.indices) return@launch
        cards.removeAt(index)
        if (cards.isEmpty()) {
            db.chatDao().delete(messageId)
        } else {
            db.chatDao().put(e.copy(payload = ChatCodec.escMap(mapOf(
                "section" to m["section"].orEmpty(),
                "cards" to ChatCodec.cardsToJson(cards)))))
        }
    }

    /** Escopo das publicações citadas (nota + esboço + seções/subpontos). */
    private suspend fun refScope(): Map<String, String> {
        val nid = noteId ?: return emptyMap()
        val refs = repo.collectNoteRefs(
            noteId = nid,
            noteText = _noteText.value,
            outlineRefsJson = outlines.get(nid)?.refsJson.orEmpty(),
            noteTitle = _noteTitle.value,
        )
        return repo.refScopeIds(refs.publications)
    }

    /** Ponto de entrada da conversa: classifica e executa. */
    private val sendMutex = Mutex()

    /** Memória curta da conversa: só a pergunta mais recente vale. */
    private sealed interface PendingAsk {
        data class Sections(val options: List<String>) : PendingAsk
        data class Insert(val count: Int) : PendingAsk
    }
    private var pendingAsk: PendingAsk? = null
    private var lastTopic: String? = null
    private var lastSection: String? = null
    private var lastExampleKind: String? = null
    private var lastWasDevelop: Boolean = false
    /** Confirmação pendente ("Adiciono X?") com a ação do "sim". */
    private var pendingConfirm: (suspend () -> Unit)? = null
    /** Títulos de cartões já inseridos (sync nunca os vira tópico). */
    private val insertedTitles = mutableSetOf<String>()
    /** Últimos títulos da nota que geraram sugestão de sync (não repete). */
    private var syncSuggestKey: String? = null

    /**
     * Ponto de entrada ÚNICO da conversa (§4 F15): mensagem livre, quick action
     * e sugestão de continuação entram todos por aqui, com o mesmo contexto.
     * Não há caminho alternativo que monte prompt diferente.
     */
    fun send(raw: String) = send(raw, postUserMessage = true, historyOverride = null)

    /**
     * #26-fix-c — núcleo do turno, compartilhado por enviar/Regenerar/Editar:
     * [postUserMessage] = false evita duplicar a pergunta já persistida;
     * [historyOverride] fixa o histórico do prompt (ex.: sem o turno reenviado).
     * Demais fluxos idênticos ao send().
     */
    private fun send(
        raw: String,
        postUserMessage: Boolean,
        historyOverride: List<ChatTurn>?,
        /** Refs dispensadas pelo usuário ("Continuar sem") neste turno. */
        waived: Set<String> = emptySet(),
    ) {
        // Mensagem vazia nunca sai: mesmo gate do web.
        val text = validateOutgoingMessage(raw) ?: return
        if (noteId == null) return
        // mínimo anti rajada/toque duplo: a UI também desabilita o envio com chatBusy
        if (_chatBusy.value) return
        // Nova pergunta cancela um gate pendente; "Continuar sem" não é nova
        // pergunta e preserva o estado até o envio.
        if (postUserMessage) {
            pendingSourceGate = null
            _sourcesNeeded.value = null
        }
        lastUserMessage = text
        // P9 — capta a sugestão ANTES de invalidá-la: origem é volátil.
        val pendingSuggestion = if (postUserMessage) _nextStepSuggestion.value else null
        val pendingSuggestionNoteId = lastSuggestionNoteId
        val pendingSuggestionScope = lastSuggestionScopeId
        // Fatia 4: uma nova fala invalida a sugestão de próximo passo.
        if (postUserMessage) {
            _nextStepSuggestion.value = null
            lastSuggestionNoteId = null
            lastSuggestionScopeId = null
        }
        currentGenerationJob = viewModelScope.launch {
            // 6.0.2: pedido explícito (“desenvolva o ponto 2”) nasce no ponto
            // 2 — o chip, o Contexto, o histórico e o card usam o mesmo escopo.
            if (postUserMessage) focusExplicitPoint(text)
            // #23-fix-c (G1): captura o escopo do turno DEPOIS do foco.
            turnScope = _chatScope.value
            // T2: qualquer envio conta como primeiro uso (banner some depois).
            settings.setChatSetupSeen()
            // #streaming-fix: zera o parcial do turno anterior ANTES de mostrar
            // "Sending"; sem isso o texto antigo reaparece durante o RAG.
            resetLocalProgress()
            // M1: um turno, um item. O turnId liga pergunta, streaming e final.
            val turnId = newId("turn")
            currentTurnId = turnId
            _activeTurn.value = TurnUiState(
                turnId = turnId,
                phase = TurnPhase.WAITING,
                startedAt = System.currentTimeMillis(),
            )
            startTurnProgress(turnId)
            _runState.value = ChatRunState.Sending
            // F4b — try canônico cobre TODA operação posterior à ativação
            // do turno: histórico, dossiê, alvo, persistência da pergunta,
            // roteamento e geração. Cleanup único no finally.
            try {
            // F2b: alvo fixo do FAB (precedência: explícito > seleção viva > nada).
            val target: DraftTarget? = _pushedContext?.let { ctx ->
                val sectionId = ctx.sectionId
                when {
                    sectionId != null && ctx.subPointId != null ->
                        DraftTarget.SubPoint(sectionId, ctx.subPointId)
                    sectionId != null -> DraftTarget.Section(sectionId)
                    else -> null
                }
            }
            val prepared = when (val r = MentorTurnLifecycle.prepare(MentorTurnLifecycle.Operations(
                loadHistory = { historyOverride ?: conversationTurnsScoped() },
                loadDossier = { dossierProvider?.invoke(target) },
                captureTarget = { d -> captureCardTarget(target, d) },
                persistQuestion = {
                    // #26-fix-c: Regenerar/Retry reusam a pergunta já persistida.
                    if (postUserMessage) {
                        post(true, "text", ChatCodec.escMap(mapOf("text" to text)))
                    }
                },
            ))) {
                is MentorTurnLifecycle.Result.Ready -> r.prepared
                is MentorTurnLifecycle.Result.Failed -> throw r.cause
            }
            var historyBefore = prepared.history
            var historyFailure = prepared.historyFailure
            val isFirst = historyBefore.none { it.fromMe }
            val dossier = prepared.dossier
            lastDossier = dossier
            val blockMinutes = if (_focusMode.value == FocusMode.WHOLE) {
                null
            } else dossier?.currentSection?.minutes
            val blockText = currentFocusText()
            activeCardTarget = prepared.target
            _chatBusy.value = true
            // Card-first: “Sim/Não” ancorado em cardGateMessageId; só o card
            // mais recente que é a última fala aceita. Antes do gate antigo.
            if (postUserMessage && resolveCardShortAnswer(text)) return@launch
            // Fase 2: “Sim/Não” do cartão de proposta é ação pendente —
            // executa antes do router/LLM, mas depois de postar a mensagem.
            if (postUserMessage && resolveProposalShortAnswer(text)) return@launch
            // T2 (Fase 2.1): ordem dos intercepts — colagem NOVA primeiro; o
            // comando explícito de materializar vence o fallback do modo colar
            // (antes, o pasteBuffer sequestrava "insira tudo na nota").
            when (com.bettertalker.app.data.copilot.ChatRouter.interceptFor(
                text,
                canStartPaste = pasteBuffer == null &&
                    _lastS34Document == null &&
                    outlines.get(noteId) == null,
                pasteActive = pasteBuffer != null,
                // #26-fix-b: só vira "material colado" se veio do clipboard.
                fromClipboard = clipboardMatches(text, currentClipboardText()),
            )) {
                // T1 (modo colar e conversar): texto longo colado, sem S-34 nem
                // esboço vinculado, vira o contexto íntegro da conversa — sem
                // persistir (sem draft/outline/attachment). Perguntas seguintes
                // usam a rota fixa minimalista (sem router/oratória/dossiê/RAG).
                com.bettertalker.app.data.copilot.ChatRouter.Intercept.NEW_PASTE -> {
                    pasteBuffer = text.take(com.bettertalker.app.data.copilot.MINIMAL_PASTE_MAX_CHARS)
                    _pasteMode.value = true
                    post(false, "text", ChatCodec.escMap(mapOf(
                        "text" to "Esboço recebido (${pasteBuffer!!.length} caracteres). " +
                            "Pergunte o que quiser sobre ele — sem vincular, sem cerimônia.")))
                    return@launch
                }
                // T2 (Fase 2): materializar a estrutura — ANTES do comando de
                // inserção pontual (T3 mini sequestraria "na nota") e ANTES do
                // fallback do modo colar (Fase 2.1).
                com.bettertalker.app.data.copilot.ChatRouter.Intercept.APPLY_STRUCTURE -> {
                    requestApplyStructure(historyBefore)
                    return@launch
                }
                com.bettertalker.app.data.copilot.ChatRouter.Intercept.PASTE_CHAT -> {
                    // C1: texto total NUNCA vai para o minimal (resposta única
                    // de conversa). Vai para o DraftSheet, uma parte por seção.
                    if (com.bettertalker.app.data.copilot.ChatRouter.isTotalTextCommand(text)) {
                        requestTotalText()
                    } else {
                        answerMinimal(text, historyBefore, isFirst)
                    }
                    return@launch
                }
                com.bettertalker.app.data.copilot.ChatRouter.Intercept.NONE -> Unit
            }
            // T3 (Mini Discurso): comando determinístico de inserção — nunca
            // vai ao LLM (funciona com qualquer provider).
            if (resolveInsertCommand(text)) return@launch
            // Texto total: divide por seção e encaminha ao DraftSheet.
            if (com.bettertalker.app.data.copilot.ChatRouter.isTotalTextCommand(text)) {
                requestTotalText()
                return@launch
            }
            // Pedido explícito de outro tempo: avisa e mantém o tempo da seção
            // (a soma do discurso não muda em silêncio).
            requestedMinutesIn(text)?.let { requested ->
                if (blockMinutes != null && requested != blockMinutes) {
                    postText(minutesMismatchNotice(blockMinutes, requested))
                }
            }
            // F5b (Modo C): estruturar texto colado de publicação numa seção
            // — determinístico, pré-split (qualquer provider).
            if (com.bettertalker.app.data.copilot.ChatRouter.isStructureFromPastedCommand(text)) {
                structureFromPasted(currentTarget())
                return@launch
            }
            // F5d (Modo B): opções/ângulos para um tema do zero — determinístico,
            // pré-split (qualquer provider).
            if (com.bettertalker.app.data.copilot.ChatRouter.isAnglesForThemeCommand(text)) {
                proposeAnglesFor(ChatIntent.extractThemeForAngles(text))
                return@launch
            }
            // FALTA-2: propor estrutura da seção — determinístico, pré-split
            // (qualquer provider). Sem seção em foco, só a palavra de escopo
            // explícita dispara (o handler orienta a focar).
            if (com.bettertalker.app.data.copilot.ChatRouter.isProposeStructureCommand(
                    text,
                    focused = _chatScope.value != null,
                )
            ) {
                proposeStructureFor(currentTarget())
                return@launch
            }
            // Fatia 4 — navegação/mentoria determinística: não monta dossiê,
            // não consulta RAG e nunca vai ao LLM.
            com.bettertalker.app.data.copilot.ChatRouter.navigationCommand(text)?.let {
                handleNavigation(it)
                return@launch
            }
            // Mentor — diagnóstico estrutural determinístico, offline e
            // read-only. Fica antes de buildTurnFor/RAG para responder <1 s.
            if (com.bettertalker.app.data.copilot.ChatRouter.isOutlineDiagnosisCommand(text)) {
                runOutlineDiagnosis()
                return@launch
            }
            if (com.bettertalker.app.data.copilot.ChatRouter.isPointCoachingCommand(text)) {
                runPointCoaching(text)
                return@launch
            }
            // AI-09 (pedido real): "Revise o rascunho acima" não cita ponto.
            // A fonte é o card/rascunho anterior do histórico; a saída é um
            // card revisado, não uma análise com oferta de reescrever.
            if (isPointRewriteRequest(text) && refersToPreviousDraft(text)) {
                val nid = noteId
                if (nid == null) {
                    postText("Abra uma nota para receber o texto revisado.")
                    return@launch
                }
                val focusWhole = _focusMode.value == FocusMode.WHOLE
                val recoveryScope = if (focusWhole) null
                else (_chatScope.value ?: _pushedContext?.sectionId)
                val draft = recoverPreviousPointDraft(nid, recoveryScope)
                if (draft == null) {
                    postText(
                        "Não recuperei com segurança o rascunho anterior. " +
                            "Gere o rascunho e peça a revisão em seguida, ou abra o ponto."
                    )
                } else {
                    runDraftRewrite(
                        draft = draft.text,
                        request = text,
                        hasSubPointContext = _pushedContext?.subPointId != null,
                        previousTargetLabel = draft.targetLabel,
                        sourceMessageId = draft.messageId,
                        sourceTargetKey = draft.targetKey,
                        recoveryScope = recoveryScope,
                    )
                }
                return@launch
            }
            // Subponto não é alvo de card neste contrato. Um pedido explícito
            // de revisão de subponto (ou foco ativo nele) não pode reescrever
            // o corpo do ponto; pede esclarecimento antes de qualquer card.
            val subPointFocus = _pushedContext?.subPointId != null
            val explicitPoint =
                com.bettertalker.app.data.copilot.OratorySession.requestedPoint(text) != null
            if (shouldClarifySubPointRewrite(text, subPointFocus, explicitPoint)) {
                postText(
                    "A revisão automática de subponto ainda não substitui o corpo do ponto. " +
                        "Abra o corpo do ponto ou peça a revisão do ponto inteiro."
                )
                return@launch
            }
            if (com.bettertalker.app.data.copilot.ChatRouter.isPointReviewCommand(text)) {
                runPointReview(text)
                return@launch
            }
            // A intenção é interna: escolhe a trilha de recuperação e o foco do
            // prompt, e nunca é exibida ao usuário.
            val intent = inferIntent(text, isFirst)
            val turnContext = buildTurnFor(
                text, intent.trainingCategory, historyBefore, isFirst, blockText, blockMinutes
            )
            // F5c: dedupe da ORIENTAÇÃO DO ORADOR — o dossiê só a repete
            // quando o bloco estrutural do S-34 (que já a carrega) não está
            // presente neste turno.
            //
            // exp/chat-quality (2026-10-21): o dossiê entra SEMPRE. O gate
            // "só quando a mensagem cita ref/seção" (H1 do A/B) rendia ~10%
            // na pergunta genérica, mas tirava do modelo o TRECHO LITERAL da
            // publicação — que é exatamente o que o Web entrega. Sem dossiê
            // o modelo responde "a fonte não traz esse texto" (medido no A34).
            // 1C.2.2B0: memória canônica do ledger. Carregada uma vez por
            // turno; falha de leitura não inventa decisões e suprime o legado.
            val promptMemory = loadDecisionPromptMemory(
                noteId = noteId,
                focusSectionId = noteFocusSectionId(),
                wholeNote = _focusMode.value == FocusMode.WHOLE,
                load = { nid -> decisionMemory.forNote(nid) },
            )
            if (!promptMemory.available) {
                android.util.Log.w(
                    "CopilotLLM",
                    "decision prompt memory unavailable; legacy approach suppressed",
                )
            }
            val contextBlock = contextBlockWithPractice(
                dossier = dossier,
                includeSpeakerNote = dossierSpeakerNoteIncluded(turnContext.structural),
                includeApproach = !promptMemory.suppressLegacyApproach,
            )
            // 1C.2.0: o corpus do verificador não pode usar memória de
            // redação/abordagem como prova. O bloco de evidências omite só
            // a abordagem; os textos resolvidos do dossiê continuam.
            val evidenceContextBlock = contextBlockWithPractice(
                dossier = dossier,
                includeSpeakerNote = dossierSpeakerNoteIncluded(turnContext.structural),
                includeApproach = false,
            )
            _chatEvidence.value = turnContext.evidence
            _runState.value = ChatRunState.Generating
            // Inventário da NOTA é determinístico: responde com os 40 refs
            // reais e os status/ações, sem depender do foco do ponto nem do
            // LLM. Evita “nada essencial pendente” quando a nota tem lacunas.
            if (com.bettertalker.app.data.copilot.isNoteSourcesInventoryQuestion(text)) {
                val noteSources = turnContext.noteSources
                if (noteSources != null && noteSources.hasRefs) {
                    postText(
                        com.bettertalker.app.data.copilot
                            .buildNoteSourcesInventoryAnswer(noteSources)
                    )
                    return@launch
                }
            }
            // Fase 4 — refinamento de seção sem geração anterior: o texto
            // atual da seção É a base. Sem isso, "reescreva"/"mais natural"
            // caíam em "ainda não gerei nenhuma parte".
            val focusedSectionId = turnContext.structural?.currentSection?.id
                ?: _chatScope.value
                ?: _pushedContext?.sectionId
            val previousOratory = lastOratory
            if (focusedSectionId != null &&
                com.bettertalker.app.data.copilot.OratorySession.isRefinement(text) &&
                (previousOratory == null ||
                    previousOratory.sectionId == null ||
                    previousOratory.sectionId != focusedSectionId)
            ) {
                val section = db.speechSectionDao().get(focusedSectionId)
                if (section != null && section.contentHtml.isNotBlank()) {
                    val mode = when (section.role) {
                        com.bettertalker.app.domain.speech.SectionRole.INTRO.name ->
                            com.bettertalker.app.data.copilot.OratoryGeneration.Mode.INTRODUCTION
                        com.bettertalker.app.domain.speech.SectionRole.CONCLUSION.name ->
                            com.bettertalker.app.data.copilot.OratoryGeneration.Mode.CONCLUSION
                        else -> com.bettertalker.app.data.copilot.OratoryGeneration.Mode.DEVELOPMENT
                    }
                    lastOratory = com.bettertalker.app.data.copilot.OratorySession.LastGeneration(
                        mode,
                        focusedSectionId,
                    )
                }
            }
            // F20-D: roteamento natural ANTES do chat — oratória, consulta
            // estrutural, réplica de proposta ou chat geral.
            val route = com.bettertalker.app.data.copilot.ChatRouter.route(
                text,
                _lastS34Document,
                turnContext.structural?.currentSection?.id ?: _chatScope.value,
                lastOratory
            )
            // Diagnóstico de sessão: route + reason, nunca o texto do usuário.
            android.util.Log.i(
                "ChatRouter",
                com.bettertalker.app.data.copilot.ChatRouter.describe(route),
            )
            // ---- P9/P12 — continuidade dentro do ciclo canônico do turno ----
            // A pergunta já foi postada, _chatBusy = true e estamos dentro do
            // try/finally: qualquer retorno daqui finaliza turno/composer.
            if (historyFailure != null) {
                if (MentorContinuityRouting.needsReferent(text)) {
                    post(
                        false, "text",
                        ChatCodec.escMap(mapOf("text" to
                            "Não consegui recuperar o histórico deste tópico. " +
                                "Qual card ou ponto você quer aprofundar?")),
                        MessageOrigin.LOCAL,
                        finalResponse = true,
                    )
                    return@launch
                }
                throw historyFailure
            }
            // P31 — leitura literal da TNM é determinística ANTES de qualquer
            // roteamento remoto (GENERAL com chave ativa também entra aqui).
            // `answerAsk` resolve localmente com TNM indexada; sem fonte, falha
            // fechada. Explicações/aplicações não casam com isDirectBibleRead
            // e seguem o roteamento pedagógico/LLM homologado.
            if (isDirectBibleRead(text)) {
                android.util.Log.i(
                    "BibleReadLocal",
                    "route=DETERMINISTIC direct=1 guideSections=${_guideSections.value.size}",
                )
                answerAsk(text, finalResponse = true)
                return@launch
            }

            val nid = noteId
            val focus = if (_focusMode.value == FocusMode.WHOLE)
                ConversationalReferentResolver.Focus.WHOLE
            else ConversationalReferentResolver.Focus.SECTION
            val scope = if (focus == ConversationalReferentResolver.Focus.WHOLE)
                null else (turnScope ?: _chatScope.value)
            val sectionTitles = _guideSections.value.associate { it.id to it.title }
            val lastResponse = historyBefore.lastOrNull { !it.fromMe }?.text
            // Mesmas fontes injetadas para #52 e para a ponte P6: um único
            // resolvedor certificado, sem segunda leitura/regravação de estado.
            val continuityLoadMessages: suspend () -> List<ConversationalReferentRecovery.Message> = {
                db.chatDao().all(nid.orEmpty()).map { e ->
                    ConversationalReferentRecovery.Message(
                        id = e.id, noteId = e.noteId, sectionId = e.sectionId,
                        payload = ChatCodec.unescMap(e.payload),
                        createdAt = e.createdAt, active = e.isActive,
                    )
                }
            }
            val continuityLoadTargetState: suspend (CardTargetKind, String) ->
                ConversationalReferentRecovery.TargetState? = { kind, id ->
                when (kind) {
                    CardTargetKind.SECTION -> db.speechSectionDao().get(id)?.let {
                        ConversationalReferentRecovery.TargetState(true, hashText(it.contentHtml))
                    }
                    CardTargetKind.NOTE -> db.noteDao().get(id)?.let {
                        ConversationalReferentRecovery.TargetState(true, hashText(it.richHtml))
                    }
                }
            }
            val resolution = if (nid != null) MentorContinuityRouting.resolveFromContext(
                request = text, noteId = nid, scope = scope, focus = focus,
                suggestion = pendingSuggestion,
                suggestionNoteId = pendingSuggestionNoteId,
                suggestionSectionId = pendingSuggestionScope,
                lastResponse = lastResponse,
                sectionTitles = sectionTitles,
                loadMessages = continuityLoadMessages,
                loadTargetState = continuityLoadTargetState,
            ) else MentorContinuityRouting.Resolution.Unavailable(
                "sem nota", IllegalStateException("sem nota"),
            )
            when (resolution) {
                is MentorContinuityRouting.Resolution.Unavailable -> {
                    android.util.Log.w("MentorContinuity", "contexto indisponível: ${resolution.reason}")
                    if (MentorContinuityRouting.needsReferent(text)) {
                        post(
                            false, "text",
                            ChatCodec.escMap(mapOf("text" to
                                "Não consegui recuperar o contexto deste tópico. " +
                                    "Qual card ou ponto você quer aprofundar?")),
                            MessageOrigin.LOCAL,
                        finalResponse = true,
                        )
                        return@launch
                    }
                    throw resolution.cause
                }
                is MentorContinuityRouting.Resolution.Ok -> when (val action = resolution.plan.action) {
                    is MentorContinuityRouting.Action.DeepenCard ->
                        answerAsk(action.topic, finalResponse = true).also { return@launch }
                    is MentorContinuityRouting.Action.ExplainSuggestion -> {
                        post(
                            false, "text",
                            ChatCodec.escMap(mapOf("text" to
                                "Próximo passo: ${action.detail.ifBlank { action.label }}.")),
                            MessageOrigin.LOCAL,
                        finalResponse = true,
                        )
                        return@launch
                    }
                    is MentorContinuityRouting.Action.ExplainActiveSection ->
                        answerAsk(action.title, finalResponse = true).also { return@launch }
                    is MentorContinuityRouting.Action.Clarify -> {
                        post(
                            false, "text",
                            ChatCodec.escMap(mapOf("text" to
                                "Não identifiquei com segurança o que aprofundar. ${action.reason}")),
                            MessageOrigin.LOCAL,
                        finalResponse = true,
                        )
                        return@launch
                    }
                    else -> Unit // ProceedNormal — fluxo existente preservado
                }
            }
            // ---- fim P9/P12 ----

            // ---- PEDAGOGY-1-MIN / P6 — ÚNICO seam produtivo da ponte ----
            // Pedidos pedagógicos não são referenciais para #52; a identidade
            // do referente vem da MESMA composição certificada, com a frase
            // canônica que a própria ponte usa. Nenhum segundo resolvedor.
            val pedagogyResolution = if (nid != null) MentorContinuityRouting.resolveFromContext(
                request = "Explique melhor",
                noteId = nid, scope = scope, focus = focus,
                suggestion = pendingSuggestion,
                suggestionNoteId = pendingSuggestionNoteId,
                suggestionSectionId = pendingSuggestionScope,
                lastResponse = lastResponse,
                sectionTitles = sectionTitles,
                loadMessages = continuityLoadMessages,
                loadTargetState = continuityLoadTargetState,
            ) else null
            val referentAction =
                (pedagogyResolution as? MentorContinuityRouting.Resolution.Ok)?.plan?.action
            // Mesma normalização de validação do #52: um card APPLIED continua
            // referente legítimo; só o status é normalizado em memória, nunca
            // o payload persistido nem o estado visível do cartão.
            val bridgedCard = (referentAction as? MentorContinuityRouting.Action.DeepenCard)
                ?.card?.let { if (it.status == CardStatus.APPLIED)
                    it.copy(status = CardStatus.AVAILABLE) else it }
            val bridgedSuggestion = if (referentAction is MentorContinuityRouting.Action.ExplainSuggestion)
                pendingSuggestion else null
            val pedagogyContext = PedagogicalContinuityBridge.Context(
                noteId = nid,
                sectionId = scope,
                focus = focus,
                lastCard = bridgedCard,
                lastCardNoteId = bridgedCard?.let { nid },
                lastCardSectionId = bridgedCard?.let { scope ?: it.targetId },
                lastSuggestion = bridgedSuggestion,
                lastSuggestionNoteId = bridgedSuggestion?.let { pendingSuggestionNoteId },
                lastSuggestionSectionId = bridgedSuggestion?.let { pendingSuggestionScope },
                lastResponse = lastResponse,
                // Precedência pertence aos fluxos certificados.
                pendingConsent = pendingSourceGate != null,
                explicitCommand = route !is com.bettertalker.app.data.copilot.ChatRouter.Route.General,
            )
            when (val pedagogy = planPedagogicalAction(
                PedagogicalContinuityBridge.dispatch(text, pedagogyContext), sectionTitles,
            )) {
                is PedagogicalAction.Reformulate -> {
                    answerAsk(pedagogy.topic, finalResponse = true, simplify = pedagogy.simplify)
                    return@launch
                }
                is PedagogicalAction.Develop -> {
                    answerAsk(pedagogy.topic, finalResponse = true)
                    return@launch
                }
                is PedagogicalAction.Clarify -> {
                    post(
                        false, "text",
                        ChatCodec.escMap(mapOf("text" to
                            "Não identifiquei com segurança o referente deste pedido. " +
                                pedagogy.reason.replaceFirstChar { it.uppercase() } + ".")),
                        MessageOrigin.LOCAL,
                        finalResponse = true,
                    )
                    return@launch
                }
                PedagogicalAction.PositiveFeedback -> {
                    // Reconhecimento sem efeito: nenhum aceite, avanço, card
                    // consumido ou inserção no editor.
                    post(
                        false, "text",
                        ChatCodec.escMap(mapOf("text" to
                            "Obrigado! Posso aprofundar ou simplificar este ponto quando quiser.")),
                        MessageOrigin.LOCAL,
                        finalResponse = true,
                    )
                    return@launch
                }
                PedagogicalAction.Delegate -> Unit // rotas/gates certificados continuam
            }
            // ---- fim P6 ----

            // Gate determinístico de fontes: só rotas que consultam o LLM.
            // Comando de refs/estrutura já retornou antes; aqui a pergunta
            // específica sobre ref bloqueante espera a decisão do usuário.
            val gateApplies = when (route) {
                is com.bettertalker.app.data.copilot.ChatRouter.Route.Oratory,
                is com.bettertalker.app.data.copilot.ChatRouter.Route.StructuralQuery,
                is com.bettertalker.app.data.copilot.ChatRouter.Route.General -> true
                else -> false
            }
            if (gateApplies) {
                android.util.Log.i(
                    "SourceGate",
                    "question refs=" + RefDetector.detect(text).joinToString {
                        "${it.raw}[${it.editionKey};p=${it.paragraph}]"
                    } + " noteRefs=" + (turnContext.noteSources?.total ?: 0) +
                        " blocking=" + (turnContext.noteSources?.blocking?.size ?: 0),
                )
            }
            val gateDecision = if (gateApplies) {
                SourceGate.decide(text, turnContext.noteSources, waived)
            } else {
                SourceGateDecision.Proceed(null)
            }
            if (gateDecision is SourceGateDecision.Ask) {
                pendingSourceGate = PendingSourceGate(
                    question = text,
                    historyBefore = historyBefore,
                    refs = gateDecision.refs,
                )
                _sourcesNeeded.value = SourcesNeededUi(
                    question = text,
                    refs = gateDecision.refs,
                )
                _runState.value = ChatRunState.Success
                return@launch
            }
            when (route) {
                is com.bettertalker.app.data.copilot.ChatRouter.Route.Mentor -> {
                    when (route.intent) {
                        com.bettertalker.app.data.copilot.MentorIntent.DIAGNOSE_OUTLINE ->
                            runOutlineDiagnosis()
                        com.bettertalker.app.data.copilot.MentorIntent.DEVELOP_POINT ->
                            runPointCoaching(text)
                        com.bettertalker.app.data.copilot.MentorIntent.REVIEW_POINT ->
                            runPointReview(text)
                    }
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.Navigate -> {
                    handleNavigation(route.action)
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.OutOfScope -> {
                    postText(route.message)
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.NothingToRefine -> {
                    postText(route.message)
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.ProposalReply -> {
                    postText(
                        if (route.accept) "Use o botão Aceitar no cartão da proposta."
                        else "Use o botão Rejeitar no cartão da proposta."
                    )
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.Oratory -> {
                    lastOratory = com.bettertalker.app.data.copilot.OratorySession.LastGeneration(
                        route.mode, route.sectionId, route.relatedSectionId
                    )
                    // Provider remoto (DeepSeek) + sua chave.
                    val remote = providerSource.resolveRemote(settings, app)
                    if (!providerSource.useRemoteRoute(remote)) {
                        postText("Configure a chave de IA na tela Modelo IA para gerar esta parte.")
                        return@launch
                    }
                    // #15a: sem S-34 vinculado NÃO há mais recusa — a rota
                    // degrada para o chat normal (seção + corpus + RAG, dossiê
                    // injetado) e o aviso suave [NO_S34_WARNING] entra no fim
                    // da resposta. Com S-34, a geração oratória ancorada segue.
                    if (shouldDegradeOratoryToChat(hasS34Document = _lastS34Document != null)) {
                        val noteType = noteId
                            ?.let { db.noteDao().get(it)?.discourseType }
                            ?.let { DiscourseType.fromNameOrDefault(it) }
                        answerRemote(
                            text, turnContext, historyBefore, isFirst, blockText, remote, contextBlock,
                            promptMemory = promptMemory,
                            evidenceContextBlock = evidenceContextBlock,
                            noS34Warning = needsS34Warning(noteType),
                            blockMinutes = blockMinutes,
                        )
                        return@launch
                    }
                    generateOratory(
                        route = route,
                        message = text,
                        remote = remote,
                        contextBlock = contextBlock,
                        evidenceContextBlock = evidenceContextBlock,
                        turnContext = turnContext,
                        promptMemory = promptMemory,
                        extraAuthorizedRefs = buildList {
                            dossier?.bibleTexts?.forEach { add(it.ref) }
                            dossier?.publicationTexts?.forEach { add(it.ref.symbol) }
                        },
                    )
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.ApplyStructure -> {
                    // T2 (Fase 2): normalmente interceptado antes do mini-voz;
                    // se chegar via router, atende do mesmo jeito.
                    requestApplyStructure(historyBefore)
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.ProposeStructure -> {
                    // FALTA-2: pré-split (vale com qualquer provider).
                    proposeStructureFor(currentTarget())
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.StructureFromPasted -> {
                    // F5b (Modo C): normalmente interceptado antes do mini-voz;
                    // se chegar via router, atende do mesmo jeito.
                    structureFromPasted(currentTarget())
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.GenerateLocalNeeds -> {
                    // #8f: Necessidades Locais — discurso curto do zero, sem esboço.
                    generateLocalNeeds(route.inputs)
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.AnglesForTheme -> {
                    // F5d (Modo B): idem — pré-split cobre o caso comum.
                    proposeAnglesFor(route.theme)
                    return@launch
                }
                is com.bettertalker.app.data.copilot.ChatRouter.Route.StructuralQuery,
                is com.bettertalker.app.data.copilot.ChatRouter.Route.General,
                // T1 (modo colar e conversar): o VM decide antes do router
                // (precisa do S-34/esboço vinculado); route() nunca emite.
                is com.bettertalker.app.data.copilot.ChatRouter.Route.PasteAndChat -> Unit
            }


            // Fase 18: com chave BYOD, a rota nova (LLM real) decide.
            // Sem chave, o motor legado local continua (comportamento atual).
            // Provider remoto (DeepSeek) + sua chave.
            // (try aberto acima cobre também as rotas com return@launch.)
            val remote = providerSource.resolveRemote(settings, app)
            if (providerSource.useRemoteRoute(remote)) {
                // Guiado seção-a-seção: determinístico, antes do LLM
                // (mesmo padrão dos comandos de referência do Bug #7).
                if (resolveSectionNav(text)) return@launch
                // T3 (Bug #7): comandos de referência são determinísticos e
                // precisam funcionar com provider ativo — postam o card
                // (📖 No acervo / ⚠️ sem fonte) em vez de irem ao modelo.
                val refsIntent = ChatIntent.classify(
                    text,
                    outlineSections.value.map { ChatIntent.SectionRef(it.title, it.body) }
                )
                if (isRefsCommand(refsIntent)) {
                    if (refsIntent is ChatIntent.Intent.OutlineRefs) answerOutlineRefs()
                    else answerCheckRefs()
                    return@launch
                }
                answerRemote(
                    text, turnContext, historyBefore, isFirst, blockText, remote, contextBlock,
                    promptMemory = promptMemory,
                    evidenceContextBlock = evidenceContextBlock,
                    blockMinutes = blockMinutes,
                    allowCard = com.bettertalker.app.data.copilot.ChatRouter.allowsCard(route),
                )
            } else {
                sendMutex.withLock {
                    if (resolveConfirm(text)) return@withLock
                    if (resolveSectionNav(text)) {
                        pendingConfirm = null
                        return@withLock
                    }
                    if (resolveDraftCommand(text) || resolveFollowUp(text) || resolveMore(text)) {
                        // usuário seguiu outro rumo: confirmação pendente expira
                        pendingConfirm = null
                        return@withLock
                    }
                    pendingAsk = null // comando explícito novo invalida a pergunta pendente
                    pendingConfirm = null
                    when (val intent = ChatIntent.classify(text, outlineSections.value.map {
                        ChatIntent.SectionRef(it.title, it.body)
                    })) {
                        is ChatIntent.Intent.Ask -> answerAsk(intent.topic)
                        is ChatIntent.Intent.Ideas -> answerIdeas(intent.sectionHint, text)
                        is ChatIntent.Intent.Example -> answerExample(intent.kind, intent.sectionHint, text)
                        is ChatIntent.Intent.Compose -> answerCompose()
                        ChatIntent.Intent.Guided -> startGuided()
                        is ChatIntent.Intent.Develop -> answerDevelop(intent.sectionHint, text)
                        ChatIntent.Intent.Summarize -> answerSummarize()
                        ChatIntent.Intent.CheckRefs -> answerCheckRefs()
                        ChatIntent.Intent.OutlineRefs -> answerOutlineRefs()
                        ChatIntent.Intent.Sections -> answerSections()
                        ChatIntent.Intent.Sync -> answerSync()
                        ChatIntent.Intent.Unlink -> answerUnlink()
                        ChatIntent.Intent.Bases -> answerBases()
                        is ChatIntent.Intent.Insert -> answerInsert(intent.index)
                        ChatIntent.Intent.Help -> post(false, "text", ChatCodec.escMap(mapOf("text" to helpText())))
                        ChatIntent.Intent.Thanks -> post(false, "text",
                            ChatCodec.escMap(mapOf("text" to "Por nada! Seguimos juntos no discurso. 🙌")))
                    }
                }
            }
            } catch (e: kotlinx.coroutines.CancellationException) {
                // Cancelamento não é erro: o discurso fica intacto e o
                // composer volta (§25 F15). M1: o parcial fica congelado.
                _activeTurn.value = _activeTurn.value?.cancelled()
                _runState.value = ChatRunState.Cancelled()
                throw e
            } catch (e: Exception) {
                // Só texto humano. Nem HTTP, nem stack, nem nome de exceção.
                // Log técnico (classe/código/tentativas, sem chave e sem conteúdo).
                val code = (e as? com.bettertalker.app.data.llm.ProviderError)?.code
                android.util.Log.e("CopilotLLM", "send failed " +
                    e.javaClass.simpleName + " code=$code attempts=" +
                    ((e as? com.bettertalker.app.data.llm.ProviderError)?.attempts))
                val msg = friendlyChatError(e)
                _activeTurn.value = _activeTurn.value?.failed(msg)
                _runState.value = ChatRunState.Error(msg)
                postText(msg)
            } finally {
                // O composer SEMPRE destrava aqui — inclusive depois de erro.
                // #23-fix-c: turno acabado — posts fora dele usam o escopo vivo.
                activeTurnProgressJob?.cancel()
                activeTurnProgressJob = null
                val finishedTurn = _activeTurn.value
                if (finishedTurn != null && finishedTurn.turnId == turnId && finishedTurn.isLive) {
                    _activeTurn.value = finishedTurn.copy(phase = TurnPhase.DONE)
                }
                android.util.Log.i(
                    "CopilotM1",
                    "turn=$turnId end phase=${_activeTurn.value?.phase} " +
                        "final=${_activeTurn.value?.finalMessageId ?: "-"}",
                )
                turnScope = null
                currentTurnId = null
                activeCardTarget = null
                activeDeliveryCorpus = emptyList()
                activeQuestionRefs = emptyList()
                currentGenerationJob = null
                _chatBusy.value = false
                activeWaivedRefs = emptyList()
                activeDeliveryCorpus = emptyList()
                activeQuestionRefs = emptyList()
                if (_runState.value is ChatRunState.Generating || _runState.value is ChatRunState.Sending) {
                    _runState.value = ChatRunState.Success
                }
            }
        }
    }

    /**
     * Contexto do turno: bloco em foco, histórico e as trilhas separadas.
     * CONTENT responde pelo "quê"; TRAINING só pelo "como apresentar" e nunca
     * entra como fonte factual.
     *
     * [history]/[isFirst]/[blockText] chegam capturados ANTES do post da
     * mensagem atual: o histórico nunca inclui a própria pergunta, e a
     * primeira mensagem é detectada de verdade.
     */
    /** #14-fix: o foco de bloco/seleção só vale no escopo Tópico (SECTION). */
    private fun scopeBlockTitle(): String? =
        if (_focusMode.value == FocusMode.WHOLE) null else _activeBlockTitle.value

    /**
     * 1C.2.2B0: seção da NOTA usada para escopar decisões. O id do S-34 não
     * serve aqui; só o escopo real do chat e o alvo empurrado. WHOLE = null.
     */
    private fun noteFocusSectionId(): String? =
        if (_focusMode.value == FocusMode.WHOLE) null
        else _chatScope.value ?: _pushedContext?.sectionId

    /**
     * "Texto total" no chat: NUNCA tenta um único texto gigante. Monta a fila
     * por seção (20+ min por sub-ponto) e entrega ao DraftSheet do editor,
     * onde cada parte é revisada/aceita antes de aplicar.
     */
    private suspend fun requestTotalText() {
        val nid = noteId ?: return
        val sections = db.speechSectionDao().forNote(nid)
            .map { it.toDomain() }
            .sortedBy { it.order }
        if (sections.isEmpty()) {
            postText(
                "Esta nota ainda não tem seções. Estruture o esboço primeiro " +
                    "ou peça uma introdução/desenvolvimento."
            )
            return
        }
        val states = sections.map { section ->
            SectionUiState(
                section = section,
                subPoints = db.subPointDao().forSection(section.id).map { it.toDomain() },
            )
        }
        val targets = totalTextTargets(states)
        if (targets.isEmpty()) {
            postText("Não encontrei seções para gerar o texto total.")
            return
        }
        val starter = draftQueueStarter
        if (starter == null) {
            postText(
                "O painel de rascunho não está disponível agora. Abra o editor e use " +
                    "⋮ → Gerar com Copilot em cada seção."
            )
            return
        }
        postText(
            "Vou gerar o texto em ${targets.size} " +
                com.bettertalker.app.data.util.plural(targets.size, "parte", "partes") +
                ", uma por seção, para respeitar " +
                "o tempo. O painel abre na primeira; revise, aceite e toque em “Próximo” " +
                "para seguir. Seções de 20+ min são divididas por sub-ponto."
        )
        starter(targets)
    }

    private suspend fun buildTurnFor(
        text: String,
        trainingCategory: com.bettertalker.app.data.domain.TrainingCategory?,
        history: List<ChatTurn>,
        isFirst: Boolean,
        blockText: String,
        blockMinutes: Int? = null,
    ): com.bettertalker.app.data.copilot.ChatTurnContext {
        // RAG real (Fase 18 §9): RoomContextPackRepository + HybridRetrieval,
        // escopo por discurso (bases prontas + vinculados + citados).
        // Verificação factual pede CONTENT: treinamento fora, sempre.
        // Refs unificadas: a MESMA lista do checklist alimenta o Copilot —
        // inclui título, mdText/plainText, esboço, seções e subpontos.
        val refs = noteId?.let {
            repo.collectNoteRefs(
                noteId = it,
                noteText = _noteText.value,
                outlineRefsJson = outlines.get(it)?.refsJson.orEmpty(),
                noteTitle = _noteTitle.value,
            )
        } ?: NoteRefs.EMPTY
        // Fonte única de status: o checklist é calculado ANTES das citações e
        // alimenta o caminho do Copilot (nunca reduz tudo a MISSING_CORPUS).
        val noteSources = noteId?.let { nid ->
            repo.noteSources(
                noteId = nid,
                outlineRefsJson = outlines.get(nid)?.refsJson.orEmpty(),
                noteText = _noteText.value,
                noteTitle = _noteTitle.value,
                refs = refs,
            )
        }
        val cited = repo.refScopeIds(refs.publications)
        // Citações com o trecho EXATO (page/paragraph), independente do top-K;
        // as sem texto entram como referência explícita.
        val citedSources = noteSources?.let { repo.citedSources(it) }
            ?: repo.citedSources(refs)
        val scope = noteScope(cited.keys.toList())
        val packRepo = com.bettertalker.app.data.repo.RoomContextPackRepository(
            com.bettertalker.app.data.repo.RoomRetrievalRepository(
                db.passageDao(), db.attachmentDao()),
            com.bettertalker.app.data.repo.RoomTrainingRepository(
                db.passageDao(), db.attachmentDao())
        )
        val pack = packRepo.buildPack(
            // #15d: query enriquecida — seção em foco + nota + seções do
            // S-34 (resumo) + prosa + pergunta.
            query = enrichedRetrievalQuery(
                blockText = blockText,
                question = text,
                sectionTitle = scopeBlockTitle(),
                noteTitle = noteId?.let { db.noteDao().get(it)?.title },
                s34SectionTitles = s34SectionTitlesForRetrieval(),
                citedRefs = citedSources.sources.map { it.reference } + citedSources.unavailable,
            ),
            scope = scope,
            includeTraining = trainingCategory != null,
            trainingCategory = trainingCategory,
            pinned = citedSources.sources,
            // Prompt recebe o motivo (edição ausente × trecho ausente); a UI
            // continua com o rótulo cru.
            unavailableRefs = citedSources.unavailableDetails
                .ifEmpty { citedSources.unavailable }
        )
        // F19-B.5: S-34 estrutural do attachment em foco (se houver).
        // Consome a B.4; NoOutline mantém o caminho legado intacto.
        val (structural, oratory) = structuralFor(cited.keys.toList(), text)
        val focusSources = noteSources?.let {
            com.bettertalker.app.data.copilot.FocusSourcesAssembler.assemble(
                refs = refs,
                noteSources = it,
                citedSources = citedSources.sources,
                pack = pack,
                dossier = lastDossier,
                question = text,
                structural = structural,
            )
        }
        return com.bettertalker.app.data.copilot.buildTurnContextFromPack(
            message = text,
            history = history,
            isFirstMessage = isFirst,
            pack = pack,
            blockTitle = scopeBlockTitle(),
            blockMinutes = blockMinutes,
            blockText = blockText,
            structural = structural,
            oratory = oratory
        ).copy(focusSources = focusSources, noteSources = noteSources)
    }

    /**
     * Títulos das seções para enriquecer a busca do RAG.
     *
     * exp/mentoria-e-verifier (2026-10-21): antes só o S-34 IMPORTADO
     * (arquivo) fornecia os títulos — numa nota criada COLANDO o esboço
     * (Tesouros) a busca ficava sem o contexto das seções, e o app
     * "não via" as partes ("ponto 2"). Agora, sem S-34 importado, entram os
     * títulos das seções DA NOTA (é a estrutura que ela tem).
     */
    private suspend fun s34SectionTitlesForRetrieval(): List<String> {
        _lastS34Document?.sections?.map { it.title }?.filter { it.isNotBlank() }
            ?.takeIf { it.isNotEmpty() }
            ?.let { return it }
        val nid = noteId ?: return emptyList()
        return db.speechSectionDao().forNote(nid).map { it.title }.filter { it.isNotBlank() }
    }

    /**
     * Estrutura do S-34 para este turno (B.4 → B.5). O ponto atual é a
     * seleção/bloco em foco; sem correspondência o estado é explícito.
     */
    private suspend fun structuralFor(
        candidateIds: List<String>,
        text: String
    ): Pair<
        com.bettertalker.app.data.copilot.OutlineStructureContext?,
        com.bettertalker.app.data.copilot.OratoryStructure.Inferred?
        > {
        val retriever = com.bettertalker.app.data.repo.S34StructuralRetriever(
            com.bettertalker.app.data.repo.S34OutlineRepository(db.s34Dao())
        )
        // F20-F1: anexos vinculados à nota (Anexos da nota) também são
        // candidatos — antes, só anexos CITADOS no texto alcançavam o chat
        // (evidência física: S-34 vinculado respondia "Não tenho a estrutura").
        // Citados primeiro (mais específicos), vinculados depois, sem duplicar.
        val linkedIds = noteId?.let { nid ->
            db.attachmentDao().all()
                .filter { it.noteId == nid } // T1: inclui o S-34 importado (indexed=false)
                .map { it.id }
        }.orEmpty()
        // #14-fix: em WHOLE o bloco/seleção não valem (sem "conclusão fantasma").
        val (effBlock, effSel) = effectiveFocusFields(
            whole = _focusMode.value == FocusMode.WHOLE,
            activeBlockTitle = _activeBlockTitle.value,
            selection = _selection.value,
        )
        for (id in s34CandidateIds(candidateIds, linkedIds)) {
            val result = retriever.retrieve(
                sourceAttachmentId = id,
                // T2 — foco unificado: o tópico empurrado manda sobre o bloco
                // ativo/seleção (que podem apontar para outro tópico ou nada).
                sectionHint = structuralHint(
                    pushedTitle = pushedSectionTitle(),
                    activeBlockTitle = effBlock,
                    selection = effSel,
                ),
                query = text
            )
            if (result !is com.bettertalker.app.data.repo.S34StructuralRetriever.Result.NoOutline) {
                val doc = com.bettertalker.app.data.repo.S34OutlineRepository(db.s34Dao())
                    .getBySource(id)
                val structural = com.bettertalker.app.data.copilot.structuralContextOf(result, doc)
                _lastS34Document = doc
                // F20-A: planejamento oratório derivado do MESMO documento.
                val oratory = doc?.let { d ->
                    (com.bettertalker.app.data.copilot.OratoryStructure.inferFrom(d, result)
                        as? com.bettertalker.app.data.copilot.OratoryStructure.Result.Ok)?.structure
                }
                return structural to oratory
            }
        }
        return null to null
    }

    /**
     * F20-D: geração oratória pelo MESMO pipeline F5 — proposta, nunca
     * editor. O alvo é o ponto resolvido pelo router (o modelo nunca escolhe).
     */
    private suspend fun generateOratory(
        route: com.bettertalker.app.data.copilot.ChatRouter.Route.Oratory,
        message: String,
        remote: ProviderFactory.RemoteConfig,
        contextBlock: String? = null,
        /** 1C.2.0: dossiê sem abordagem/memória, só para o corpus do gate. */
        evidenceContextBlock: String? = null,
        turnContext: com.bettertalker.app.data.copilot.ChatTurnContext,
        /** 1C.2.2B0: memória canônica do ledger, no conteúdo volátil. */
        promptMemory: DecisionPromptMemoryResult = DecisionPromptMemory.notApplicable(),
        // 6.0.5 — refs do dossiê da nota que também foram para o prompt. O
        // gate de fidelidade não pode chamar de "inventada" uma citação que
        // o modelo recebeu do dossiê (falso positivo Gênesis 5:5 na A34).
        extraAuthorizedRefs: List<String> = emptyList(),
    ) {
        // #15a: sem S-34 o chamador degrada para o chat (com aviso suave);
        // este guard é defensivo — estado impossível pelo fluxo do sendMessage.
        val doc = _lastS34Document ?: return
        val view = route.sectionId?.let {
            com.bettertalker.app.data.s34.S34StructuralRetrieval.scopeToSection(doc, it)
        }
        val spec = com.bettertalker.app.data.copilot.OratoryGeneration.spec(
            route.mode, doc, view, route.action,
            // #16-fix-e: popula referenceTexts com os textos das refs BÍBLICAS
            // do esboço (acervo nwt) — mata a contradição "NÃO disponível" no
            // prompt da oratória e alimenta o gate via authorizedRefTexts.
            com.bettertalker.app.data.copilot.OratoryGeneration.referenceTextsFor(
                doc.sections,
            ) { raw -> repo.biblePassages(raw).map { it.passage.text } },
            // AI-03/AI-04: o ponto citado para relação leva conteúdo real
            // ao prompt (não apenas o ID).
            relatedSectionId = route.relatedSectionId,
        )
        if (spec is com.bettertalker.app.data.copilot.OratoryGeneration.Result.CannotGenerate) {
            postText(spec.blocked.message)
            return
        }
        val ready = (spec as com.bettertalker.app.data.copilot.OratoryGeneration.Result.Ready).spec
        val focus = currentFocusText()
        // T2 (Bug #14) + 6.0.2: o S-34 usa ids próprios (sec-N) e a nota usa
        // UUIDs. Resolve a seção da NOTA antes de montar bloco/alvo; se um id
        // explícito não casar, não caia no foco antigo (isso aplicava o texto
        // do ponto 2 no ponto 1).
        val noteSections = noteId?.let { db.speechSectionDao().forNote(it) }.orEmpty()
        val noteRefs = noteSections.map {
            NoteSectionRef(
                id = it.id,
                order = it.order,
                role = runCatching { SectionRole.valueOf(it.role) }
                    .getOrDefault(SectionRole.BODY),
                title = it.title,
            )
        }
        val s34Refs = doc.sections.map { S34SectionRef(it.id, it.order, it.title) }
        val focusRef = _chatScope.value?.let { id -> noteRefs.firstOrNull { it.id == id } }
            ?: sectionForFocus(focus)?.let { entity ->
                noteRefs.firstOrNull { it.id == entity.id }
            }
        val sectionRef = when {
            ready.mode == com.bettertalker.app.data.copilot.OratoryGeneration.Mode.INTRODUCTION ->
                resolveOratoryNoteSection("", ready.mode, noteRefs)
            ready.mode == com.bettertalker.app.data.copilot.OratoryGeneration.Mode.CONCLUSION ->
                resolveOratoryNoteSection("", ready.mode, noteRefs)
            route.sectionId != null ->
                resolveOratoryNoteSection(
                    sectionId = route.sectionId,
                    mode = ready.mode,
                    noteSections = noteRefs,
                    s34Sections = s34Refs,
                )
            else -> focusRef
        }
        val section = sectionRef?.let { ref ->
            noteSections.firstOrNull { it.id == ref.id }
        }
        if (section == null) {
            val requested = doc.sections
                .firstOrNull { it.id == route.sectionId }
                ?.title
                ?.takeIf { it.isNotBlank() }
            postText(
                if (requested != null) {
                    "Não identifiquei “$requested” nesta nota. " +
                        "Confira a estrutura no editor e tente de novo."
                } else {
                    "Não identifiquei essa seção nesta nota. " +
                        "Confira a estrutura no editor e tente de novo."
                }
            )
            return
        }
        // #16-fix-b: o LLM precisa ver a PROSA da seção (não só o título via
        // pushedFirstFocus). O bloco real (título + contentHtml) alimenta o
        // request, os blocos da proposta e o ANTES/DEPOIS do card — e mantém
        // a invariante do aceite (`block.contains(focus)`).
        // 1C.2.2B0 P1+P5: a memória E o dossiê da geração oratória devem
        // acompanhar a seção efetivamente resolvida (section), e não o foco
        // anterior do chat. Recarrega o ledger para o id persistido da seção
        // resolvida; obtém o dossiê da mesma seção via dossierProvider.
        val resolvedPromptMemory = loadDecisionPromptMemory(
            noteId = noteId,
            focusSectionId = section.id,
            wholeNote = false,
            load = { nid -> decisionMemory.forNote(nid) },
        )
        val resolvedDossier = try {
            dossierProvider?.invoke(
                DraftTarget.Section(section.id),
            )
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            null
        }
        val oratoryResolution = com.bettertalker.app.data.copilot.OratoryContextResolver.resolve(
            sectionId = section.id,
            resolvedDossier = resolvedDossier,
            includeSpeakerNote = dossierSpeakerNoteIncluded(turnContext.structural),
            practiceContext = _practiceContext.value,
            promptBuilder = dossierPromptBuilder,
        )
        val resolvedExtraAuthorizedRefs = oratoryResolution.authorizedRefs
        // AI-03/AI-04: o ponto relacionado está no prompt e suas refs são
        // autorizadas pelo MESMO ponto de extensão do gate central
        // (`extraAuthorizedRefs`); nenhuma regra de proveniência nova.
        val fidelityRefs = (resolvedExtraAuthorizedRefs +
            ready.previous?.references.orEmpty().map { it.label } +
            ready.related?.references.orEmpty().map { it.label })
            .distinct()
        val oratoryContextBlock = oratoryResolution.contextBlock
        val block = oratoryFocusBlock(
            sectionTitle = section.title,
            sectionContentHtml = section.contentHtml,
            fallbackFocus = focus,
        )
        // Transição: o bloco é do ponto atual, mas o card aponta para o PRÓXIMO
        // ponto. Resolve o nextSectionId (sec-N) pela mesma tabela, nunca pelo
        // foco antigo.
        val targetRef = if (
            ready.mode == com.bettertalker.app.data.copilot.OratoryGeneration.Mode.TRANSITION
        ) {
            val nextId = ready.nextSectionId
            if (nextId == null) {
                postText(
                    "Não identifiquei o próximo ponto desta transição nesta nota. " +
                        "Confira a estrutura no editor."
                )
                return
            }
            resolveOratoryNoteSection(
                sectionId = nextId,
                mode = com.bettertalker.app.data.copilot.OratoryGeneration.Mode.DEVELOPMENT,
                noteSections = noteRefs,
                s34Sections = s34Refs,
            ) ?: resolveOratoryNoteSection(
                sectionId = nextId,
                mode = com.bettertalker.app.data.copilot.OratoryGeneration.Mode.CONCLUSION,
                noteSections = noteRefs,
                s34Sections = s34Refs,
            )
        } else {
            sectionRef
        }
        val targetSection = targetRef?.let { ref ->
            noteSections.firstOrNull { it.id == ref.id }
        }
        if (targetSection == null) {
            postText(
                "Não identifiquei o alvo desta geração nesta nota. " +
                    "Confira a estrutura no editor e tente de novo."
            )
            return
        }
        val cardTarget = cardTargetForSection(
            sectionId = targetSection.id,
            label = targetSection.title,
            contentHtml = targetSection.contentHtml,
            capturedFrom = CardCapturedFrom.ACTIVE_BLOCK,
            capturedAt = System.currentTimeMillis(),
        )
        val suggestedAction = if (
            route.action == com.bettertalker.app.data.copilot.OratoryGeneration.Action.REPLACE
        ) {
            CardSuggestedAction.REPLACE
        } else {
            CardSuggestedAction.APPEND
        }
        try {
            val provider = providerSource.createFor(remote, app)
            val oratoryBudget = OutputBudget.oratory(
                focusChars = block.length,
                minutes = ready.minutes ?: lastDossier?.currentSection?.minutes,
            )
            // Fase 4: a oratória deixa de pedir JSON de proposta e passa a
            // devolver texto aplicável, que o app transforma em card. O alvo
            // já foi capturado acima; o modelo nunca escolhe a seção.
            val cardPrompt = com.bettertalker.app.data.copilot.OratoryGeneration
                .buildCardPrompt(ready, message)
            val res = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                provider.generate(
                    com.bettertalker.app.data.llm.LlmRequest(
                        text = block,
                        action = com.bettertalker.app.data.llm.LlmAction.CHAT,
                        message = cardPrompt,
                        responseFormat = ResponseFormat.TEXT,
                        maxOutputTokens = oratoryBudget,
                        maxOutputTokensCap = OutputBudget.ORATORY_MAX,
                        // P4: o dossiê (oratoryContextBlock) fica no contextBlock
                        // (system, estável, cache preservado); a memória canônica
                        // da seção resolvida entra SOMENTE no userContextBlock
                        // (volátil, fora do system e do corpus de evidências).
                        // P7: structural/oratory do turnContext podem representar o
                        // foco anterior (seção A) quando a geração é para a seção
                        // resolvida (B). Omitir evita que a estrutura S-34 da
                        // seção A vaze para o system; a estrutura correta já está
                        // na mensagem (buildCardPrompt) e nas referências.
                        contextBlock = oratoryContextBlock?.takeIf { it.isNotBlank() },
                        userContextBlock = resolvedPromptMemory.block,
                        structural = null,
                        oratory = null,
                        blockTitle = section.title,
                        blockMinutes = ready.minutes ?: lastDossier?.currentSection?.minutes,
                    )
                )
            }
            val oratoryCut = res.meta.finishReason == "length"
            android.util.Log.i(
                "CopilotLLM",
                generationTelemetry(
                    route = "oratory-card",
                    text = res.text,
                    budget = res.meta.budget,
                    finishReason = res.meta.finishReason,
                    truncated = oratoryCut,
                    thinking = res.meta.thinking,
                    attempts = res.meta.attempts,
                    retries = res.meta.retries,
                ).line(),
            )
            if (oratoryCut) {
                postText(
                    "A resposta da oratória foi cortada pelo limite de tokens. " +
                        "Tente novamente ou reduza o foco desta seção."
                )
                return
            }
            val cardText = extractCardText(res.text)
            if (cardText == null) {
                // Fail-open: não inventa card a partir de análise; o texto
                // volta como conversa e o usuário pode pedir novamente.
                post(
                    false,
                    "text",
                    ChatCodec.escMap(mapOf("text" to res.text)),
                )
                return
            }
            // Fidelidade estrita mantida: o mesmo gate da oratória agora
            // audita o texto do card, e remoções do verificador entram no
            // texto final (não no payload de conversa).
            val originalFidelity = com.bettertalker.app.data.copilot.OratoryFidelityCheck
                .check(res.text, ready, fidelityRefs)
            val cleanedResponse = cleanOratoryResponse(res.text, ready, fidelityRefs)
            val cleanedCardText = extractCardText(cleanedResponse.text)
            if (cleanedCardText == null) {
                val fallback = cleanedResponse.text.ifBlank {
                    "Não consegui entregar este card sem referências sem apoio. Tente regenerar."
                }
                post(false, "text", ChatCodec.escMap(mapOf("text" to fallback)))
                return
            }
            if (!cleanedResponse.report.ok) {
                postText(
                    "Não consegui entregar este card sem referências sem apoio. " +
                        "Tente regenerar."
                )
                return
            }
            val fidelityNotice = if (originalFidelity.ok) {
                null
            } else {
                "⚠️ Revise: removi do texto referências/números sem apoio."
            }
            if (fidelityNotice != null) {
                android.util.Log.w(
                    "CopilotLLM",
                    "oratória-card: aviso de fidelidade " +
                        "(invented=[${originalFidelity.inventedReferences.joinToString()}] " +
                        "outOfScope=[${originalFidelity.outOfScopeReferences.joinToString()}] " +
                        "pending=[${originalFidelity.pendingSourceReferences.joinToString()}] " +
                        "attributed=[${originalFidelity.unsupportedAttributions.joinToString()}] " +
                        "leaked=${originalFidelity.leakedReferences.size} " +
                        "unsupported=${originalFidelity.unsupportedNumbers.size})"
                )
            }
            // P7: o corpus factual do gate é SÓ fonte tipada e recuperada
            // (`oruaryDocumentarySources`): textos do dossiê compatível (RESOLVED;
            // passagens PARCIAIS ficam fora do corpus integral) + textos
            // recuperados dos refs do spec do S-34. Contexto estrutural
            // (dossiê inteiro), texto do editor, memória canônica e
            // contexto de prática continuam no prompt como contexto
            // (userContextBlock/structural), nunca como evidência.
            val cardSources = OratoryGeneration.oruaryDocumentarySources(resolvedDossier, ready, section.id)
            activeDeliveryCorpus = cardSources.map { it.text }
            activeQuestionRefs = emptyList()
            val verified = verifyGeneratedText(
                cleanedCardText,
                turnContext = null,
                documentarySources = cardSources,
            )
            if (verified.text.isBlank()) {
                postText(verified.notice
                    ?: "Trecho sem fonte verificável; nenhum card foi criado.")
                return
            }
            if (verified.metrics.hasFlags) {
                val strictChars = verified.text
                    .removeSuffix(GroundednessVerifier.REMOVAL_NOTICE).length
                android.util.Log.i(
                    "CopilotLLM",
                    "verifier oratory-card: flags=${verified.metrics.summary()} " +
                        "flaggedChars=${verified.metrics.flaggedChars} " +
                        "strictChars=$strictChars",
                )
            }
            val (cleanText, removalNotice) = stripRemovalNotice(verified.text)
            val finalCardText = if (verified.hasRemovals) cleanText else cleanedCardText
            val finalResponse = if (finalCardText == cleanedCardText) {
                cleanedResponse.text
            } else {
                replaceCardTextBlock(cleanedResponse.text, finalCardText) ?: run {
                    postText(
                        "Não consegui atualizar o card sem as referências sem apoio. " +
                            "Tente regenerar."
                    )
                    return
                }
            }
            val previous = activeCardTarget
            activeCardTarget = cardTarget
            try {
                val messageId = post(
                    fromMe = false,
                    kind = "text",
                    payload = ChatCodec.escMap(mapOf("text" to finalResponse)),
                    cardOrigin = CardOrigin.ORATORY,
                    cardSuggestedAction = suggestedAction,
                )
                val notice = listOfNotNull(fidelityNotice, removalNotice, verified.notice)
                    .joinToString(" ").ifBlank { null }
                if (messageId != null && notice != null) {
                    _cardVerificationNotices.value =
                        _cardVerificationNotices.value + (messageId to notice)
                }
            } finally {
                activeCardTarget = previous
            }
        } catch (e: kotlinx.coroutines.CancellationException) {
            _runState.value = ChatRunState.Cancelled()
            throw e
        } catch (e: Exception) {
                postText(friendlyChatError(e))
        }
    }

    /**
     * Escopo por discurso (§9): bases prontas + anexos vinculados à nota +
     * citados na nota/esboço — mesma composição do askScoped legado, mas
     * particionado estruturalmente (sourceType) em vez de por título.
     */
    private suspend fun noteScope(extraIds: List<String>): com.bettertalker.app.data.domain.RetrievalScope {
        val full = com.bettertalker.app.data.repo.RoomPublicationRepository(db.attachmentDao()).scope()
        val allowed = mutableSetOf<String>()
        for (pub in BASE_PUBS) {
            db.attachmentDao().baseReady(pub.slot)?.let { allowed += it.id }
        }
        if (noteId != null) {
            allowed += db.attachmentDao().all()
                .filter { it.noteId == noteId && it.indexed }.map { it.id }
        }
        allowed += extraIds
        return com.bettertalker.app.data.domain.RetrievalScope(
            contentSourceIds = full.contentSourceIds.filter { it in allowed },
            trainingSourceIds = full.trainingSourceIds.filter { it in allowed }
        )
    }

    /**
     * T1 (modo colar e conversar) — resposta minimalista sobre o esboço
     * colado íntegro: sem router, oratória, dossiê, retrieval ou TAIL.
     * Gate em modo aviso (nunca remove); insuficiência e "⚠️ Revise"
     * seguem os mesmos padrões do modo padrão.
     */
    private suspend fun answerMinimal(
        text: String,
        history: List<ChatTurn>,
        isFirst: Boolean,
    ) {
        val remote = providerSource.resolveRemote(settings, app)
        if (!providerSource.useRemoteRoute(remote)) {
            postText("Configure a chave de IA na tela Modelo IA para conversar sobre o esboço.")
            return
        }
        val pasted = pasteBuffer
        if (pasted.isNullOrBlank()) {
            postText("Cole o esboço de novo — perdi o texto colado.")
            return
        }
        val provider = providerSource.createFor(remote, app)
        // 1C.2.2B0: no modo colar, só o ledger confirmado vira memória. O
        // resumo rolante não promove falas do histórico a decisão. O bloco
        // entra como CONTEÚDO da mensagem; o system continua minimalista.
        val promptMemory = loadDecisionPromptMemory(
            noteId = noteId,
            focusSectionId = noteFocusSectionId(),
            wholeNote = _focusMode.value == FocusMode.WHOLE,
            maxChars = MINIMAL_MEMORY_MAX_CHARS,
            load = { nid -> decisionMemory.forNote(nid) },
        )
        val messageWithMemory =
            com.bettertalker.app.data.copilot.minimalMemoryPrefix(promptMemory.block) + text
        val res = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            provider.generate(
                com.bettertalker.app.data.llm.LlmRequest(
                    text = pasted,
                    action = com.bettertalker.app.data.llm.LlmAction.CHAT,
                    message = messageWithMemory,
                    history = history,
                    isFirstMessage = isFirst,
                    minimalPaste = pasted,
                    // C1: conversa sobre o esboço; texto completo não passa
                    // por aqui (o chamador encaminha ao DraftSheet).
                    maxOutputTokens = OutputBudget.minimal(
                        pastedChars = pasted.length,
                        asksForFullText = false,
                    ),
                    maxOutputTokensCap = OutputBudget.MINIMAL_MAX,
                )
            )
        }
        val outText = truncateIfCut(res.text, res.meta.finishReason)
        val truncated = res.meta.finishReason == "length" || outText != res.text
        android.util.Log.i(
            "CopilotLLM",
            generationTelemetry(
                route = "minimal-paste",
                text = outText,
                budget = res.meta.budget,
                finishReason = res.meta.finishReason,
                truncated = truncated,
                thinking = res.meta.thinking,
                attempts = res.meta.attempts,
                        retries = res.meta.retries,
            ).line(),
        )
        // Gate em modo aviso: o esboço colado É a fonte — nada é removido,
        // só avisado. Corpus = texto íntegro (o modelo citou o esboço).
        val corpus = listOf(pasted)
        activeDeliveryCorpus = corpus
        activeQuestionRefs = questionVerseAliases(pasted)
        val outcome = verifyChatTextForDelivery(outText, corpus, activeQuestionRefs)
        val verified = outcome.result
        // Nível 0: o strict shadow mede o “antes” (o que seria removido) sem
        // alterar o texto entregue. Só métricas, nunca conteúdo.
        val strictShadow = GroundednessVerifier.verify(outText, corpus)
        if (verified.metrics.hasFlags || strictShadow.metrics.hasFlags) {
            val strictChars = strictShadow.text
                .removeSuffix(GroundednessVerifier.REMOVAL_NOTICE).length
            android.util.Log.i(
                "CopilotLLM",
                "verifier minimal: flags=${verified.metrics.summary()} " +
                    "flaggedChars=${verified.metrics.flaggedChars} " +
                    "keptChars=${verified.text.length} strictChars=$strictChars",
            )
        }
        val notice = outcome.notice
        val finalText = if (notice == null) verified.text else verified.text + "\n\n" + notice
        post(false, "text", ChatCodec.escMap(mapOf("text" to finalText)), MessageOrigin.COPILOT,
            durationMs = res.meta.durationMs, truncated = truncated)
    }

    /**
     * Rota nova (Fase 18): inferIntent → ContextPack → provider real.
     * Sem fallback silencioso para o motor legado: se o provider falhar,
     * o erro honesto sobe para o catch do send() (§5).
     */
    /**
     * Fase 2 — versículos literais do S-34 atual, uma única consulta ao
     * resolvedor confiável. Refs não encontradas são omitidas.
     */
    private suspend fun resolveStructuralBibleDocuments(
        turnContext: com.bettertalker.app.data.copilot.ChatTurnContext,
    ): List<com.bettertalker.app.data.copilot.RecoveredDocument> {
        val refs = structuralBibleRefs(turnContext)
        if (refs.isEmpty()) return emptyList()
        return resolveBibleDocuments(
            refs,
            RoomReferenceResolver(db.passageDao(), db.attachmentDao()),
        )
    }

    /**
     * Chaves canônicas das refs da SEÇÃO EM FOCO (S-34), para o inventário
     * priorizar o que o usuário está desenvolvendo. Puro/testável.
     */
    private fun focusRefKeys(
        turnContext: com.bettertalker.app.data.copilot.ChatTurnContext,
    ): Set<String> {
        val current = turnContext.structural?.currentSection ?: return emptySet()
        val text = buildString {
            append(current.content).append('\n')
            current.references.forEach { append(it.rawText).append('\n') }
            current.subsections.forEach { sub ->
                append(sub.content).append('\n')
                sub.references.forEach { append(it.rawText).append('\n') }
            }
        }
        return NoteRefsCollector.collect(mdText = text).publications
            .map { NoteRefsCollector.sourceKey(it) }
            .toSet()
    }

    private suspend fun answerRemote(
        text: String,
        turnContext: com.bettertalker.app.data.copilot.ChatTurnContext,
        history: List<ChatTurn>,
        isFirst: Boolean,
        blockText: String,
        remote: ProviderFactory.RemoteConfig,
        contextBlock: String? = null,
        /** 1C.2.2B0: memória canônica do ledger, no conteúdo volátil. */
        promptMemory: DecisionPromptMemoryResult = DecisionPromptMemory.notApplicable(),
        /**
         * 1C.2.0: bloco de evidências sem abordagem/memória de redação.
         * Usado só pelo corpus do verificador; o prompt continua recebendo
         * [contextBlock] completo.
         */
        evidenceContextBlock: String? = null,
        /** #15a: rota sem S-34 degradada → aviso suave no fim da resposta. */
        noS34Warning: Boolean = false,
        /** Tempo da seção em foco (extensão alvo do texto longo). */
        blockMinutes: Int? = null,
        /** Fase 4: explicação/análise não vira card, mesmo com marcador. */
        allowCard: Boolean = true,
    ) {
        // #17-fix: a rota de chat respeita o chip (Rápido = low / Profundo = high);
        // rotas estruturadas (oratória/proposta) forçam "none" dentro do provider.
        val provider = providerSource.createFor(
            remote, app, thinkingEffortFor(_thinkingMode.value)
        )
        // Inversão de contexto (correção): o payload recebe AMBOS — o dossiê
        // (metadados, via contextBlock) E a prosa em foco (via text).
        // Nunca zera: sem a prosa, o modelo vê só o plano e "revise esta
        // seção" sai genérico. O dossiê complementa, não substitui.
        // T3 (acesso bíblico): refs citadas NA PERGUNTA → texto literal da TNM
        // por ref exata (findByRef). P4: só quando a pergunta cita uma ref —
        // nunca varre a Bíblia por padrão. O bloco entra no prompt E no corpus
        // do gate (citação legítima não é removida).
        val questionVerses = if (text.isNotBlank()) repo.biblePassages(text, 4) else emptyList()
        // T1 (expert em publicações): trechos de publicações citadas NA
        // PERGUNTA (mesmo padrão dos versículos; P4: só com citação).
        val questionPubs = if (text.isNotBlank()) repo.publicationPassages(text, 3) else emptyList()
        // 6.0.5 — pergunta sobre fonte específica. Capítulo bíblico
        // (`Je 29`) não passava pelo findByRef de versículo; usa o MESMO
        // leitor do sheet/reader. Depois de montar a evidência, o modo fonte
        // omite S-34/dossiê/histórico para o modelo não responder sobre o
        // ponto atual (regressão A34 6.0.4).
        val detectedPubRefs = if (text.isNotBlank()) RefDetector.detect(text) else emptyList()
        val detectedBibleChapters =
            if (text.isNotBlank()) RefDetector.detectBibleChapters(text) else emptyList()
        val bibleChapterPassage = if (detectedBibleChapters.isNotEmpty()) {
            BiblePassageReader(
                RoomBiblePassageSource(db.passageDao(), db.attachmentDao())
            ).read(text)
        } else {
            null
        }
        val sourceQuestionMode = run {
            val hasDetectedSourceRef = detectedPubRefs.isNotEmpty() ||
                detectedBibleChapters.isNotEmpty() ||
                questionPubs.isNotEmpty() ||
                questionVerses.isNotEmpty() ||
                bibleChapterPassage?.verses?.isNotEmpty() == true
            isSourceQuestionMessage(text, hasDetectedSourceRef)
        }
        val sourceInterpretations = buildList {
            detectedPubRefs.forEach { add(refDisplayLabel(it)) }
            detectedBibleChapters.forEach { add("${it.label} ${it.chapter} — Bíblia") }
            bibleChapterPassage?.takeIf { it.verses.isNotEmpty() }?.let {
                add("${it.displayRef} — Bíblia (${it.sourceLabel})")
            }
        }.distinct()
        val sourceEvidence = buildList {
            questionPubs.forEach {
                add(
                    SourceQuestionEvidence(
                        reference = it.passage.ref.ifBlank { it.source },
                        text = it.passage.text,
                        label = it.source,
                    )
                )
            }
            questionVerses.forEach {
                add(
                    SourceQuestionEvidence(
                        reference = it.passage.ref,
                        text = it.passage.text,
                        label = it.source,
                    )
                )
            }
            bibleChapterPassage?.verses?.forEach {
                add(
                    SourceQuestionEvidence(
                        reference = it.ref,
                        text = it.text,
                        label = bibleChapterPassage.sourceLabel,
                    )
                )
            }
        }.distinctBy { it.reference }
        val sourceQuestionBlock = if (sourceQuestionMode) {
            buildSourceQuestionBlock(
                question = text,
                interpretations = sourceInterpretations,
                evidence = sourceEvidence,
            )
        } else {
            null
        }
        // 1C.2.2B0: o resumo rolante não entra mais no prompt. Decisões
        // confirmadas vêm do ledger, no conteúdo volátil (userContextBlock);
        // o histórico continua disponível sem autoridade de consenso.
        // Fase 1 (contexto fiel): inventário COMPLETO das refs da nota, com
        // status do acervo. É metadado (não o texto) e entra no prefixo
        // estável; os trechos citados na pergunta atual vão no user.
        var refsCount = 0
        var inventoryChars = 0
        val refsInventory = try {
            val nid = noteId
            if (nid == null) null else {
                val outlineRefsJson = outlines.get(nid)?.refsJson.orEmpty()
                val noteSources = turnContext.noteSources ?: repo.noteSources(
                    noteId = nid,
                    outlineRefsJson = outlineRefsJson,
                    noteText = _noteText.value,
                    noteTitle = _noteTitle.value,
                )
                com.bettertalker.app.data.copilot.buildNoteRefsInventory(
                    sources = noteSources,
                    focusKeys = focusRefKeys(turnContext),
                ).takeIf { it.isNotBlank() }?.also { inventory ->
                    refsCount = noteSources.total
                    inventoryChars = inventory.length
                    android.util.Log.i(
                        "CopilotLLM",
                        "chat refs inventory: refs=${noteSources.total} chars=${inventory.length}",
                    )
                }
            }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            null
        }
        // C2.1: bloco das fontes do ponto atual (subponto → seção → pack →
        // pergunta). Entra no prefixo estável; o que já está no dossiê/pack
        // não repete texto.
        val focusSources = turnContext.focusSources
        _focusSources.value = focusSources
        lastFocusPack = turnContext.pack
        lastFocusStructural = turnContext.structural
        lastFocusQuestion = text
        val focusBlock = focusSources?.block?.takeIf { it.isNotBlank() }
        val focusChars = focusBlock?.length ?: 0
        if (focusSources != null) {
            android.util.Log.i("CopilotLLM", focusSources.telemetryLine())
        }
        // C2.4: uma linha por ref do ponto (e por omitida), sem texto do
        // usuário. Metadados apenas: unidade, status, destino e motivo.
        focusSources?.entries?.forEach { source ->
            if (source.origin == FocusOrigin.SUBPOINT ||
                source.origin == FocusOrigin.SECTION ||
                source.destination == FocusDestination.OMITTED
            ) {
                android.util.Log.i(
                    "CopilotLLM",
                    "focus ref: ${source.reference} | unit=${source.unit ?: "-"} | " +
                        "status=${source.status} | dest=${source.destination} | " +
                        "extra=${source.extra} | reason=${source.omissionReason ?: "-"}",
                )
            }
        }
        // Estável entre turnos (cache): inventário + foco + dossiê. A memória
        // do ledger é volátil e entra no userContextBlock.
        val waivedBlock = SourceGate.waivedBlock(activeWaivedRefs)
        val stableContextBlock = listOfNotNull(
            refsInventory, focusBlock, contextBlock, waivedBlock,
        )
            .filter { it.isNotBlank() }
            .joinToString("\n\n")
            .ifBlank { null }
        // 1C.2.0: o corpus do verificador usa a versão SEM memória e SEM
        // abordagem. O prompt do modelo continua recebendo o bloco completo.
        val evidenceStableContextBlock = listOfNotNull(
            refsInventory, focusBlock, evidenceContextBlock, waivedBlock,
        )
            .filter { it.isNotBlank() }
            .joinToString("\n\n")
            .ifBlank { null }
        // Volátil: lente da nota (foco + vizinhas) e trechos citados agora.
        val noteLens = buildNoteLensBlock(
            noteTitle = _noteTitle.value,
            sections = _guideSections.value.map {
                NoteLensSection(id = it.id, title = it.title, minutes = it.minutes)
            },
            focusId = _chatScope.value.takeIf { _focusMode.value == FocusMode.SECTION },
            whole = _focusMode.value == FocusMode.WHOLE,
        )
        val volatileContextBlock = if (sourceQuestionMode) {
            null
        } else {
            listOfNotNull(
                combineContextBlocks(noteLens, questionVerses, questionPubs),
                promptMemory.block,
            ).joinToString("\n\n").ifBlank { null }
        }
        // Corpus do gate: tudo o que foi injetado, estável + volátil. No
        // modo fonte, só o bloco da fonte (o dossiê/S-34 não foi enviado).
        val effectiveContextBlock = if (sourceQuestionMode) {
            sourceQuestionBlock
        } else {
            combineContextBlocks(
                evidenceStableContextBlock,
                questionVerses,
                questionPubs,
            )
        }
        if (questionVerses.isNotEmpty()) {
            android.util.Log.i(
                "CopilotLLM",
                "chat remoto: ${questionVerses.size} versículo(s) da pergunta injetado(s)"
            )
        }
        if (questionPubs.isNotEmpty()) {
            android.util.Log.i(
                "CopilotLLM",
                "chat remoto: ${questionPubs.size} trecho(s) de publicação da pergunta injetado(s)"
            )
        }
        // Texto longo com o tempo da SEÇÃO: orçamento dinâmico e thinking off.
        // Só entra quando a mensagem pede para escrever texto/diálogo; uma
        // pergunta de orientação continua no orçamento normal do chat.
        val longKind = longTextKindOf(lastDossier?.discourseType)
        val longRequest = if (blockMinutes != null && blockMinutes > 0 &&
            com.bettertalker.app.data.copilot.ChatRouter.isLongTextGenerationRequest(text)
        ) {
            (longTextRequestFor(
                kind = longKind,
                scope = LongTextScope.SECTION,
                sectionMinutes = blockMinutes,
            ) as? LongTextResolution.Ready)?.request
        } else {
            null
        }
        // HTTP fora da Main (§50): NetworkOnMainThreadException virava erro
        // genérico silencioso. Retrieval Room permanece onde está (provado
        // em aparelho); só a rede desce para IO.
        val res = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            provider.generate(
                com.bettertalker.app.data.llm.LlmRequest(
                    text = if (sourceQuestionMode) "" else focusTextForLlm(blockText),
                    action = com.bettertalker.app.data.llm.LlmAction.CHAT,
                    message = text,
                    // Modo fonte: sem histórico, para `jr 29` e `Je 29` não
                    // se contaminarem no turno seguinte.
                    history = if (sourceQuestionMode) emptyList() else history,
                    isFirstMessage = if (sourceQuestionMode) true else isFirst,
                    // #11-fix: folga quando há ref do acervo resolvida na pergunta.
                    // Texto longo: orçamento do pedido (2048..8192).
                    maxOutputTokens = longRequest
                        ?.let { OutputBudget.longText(it).maxTokens }
                        ?: answerOutputBudget(
                            sourceQuestionMode ||
                                questionVerses.isNotEmpty() || questionPubs.isNotEmpty()
                        ),
                    // C1: o retry por length do chat sobe até 4.096; texto
                    // longo pode usar o teto absoluto de 8.192.
                    maxOutputTokensCap = if (longRequest != null) {
                        OutputBudget.MAX
                    } else {
                        OutputBudget.CHAT_WITH_SOURCES
                    },
                    // F2.3 §10: o RAG NUNCA desaparece com foco. O dossiê do
                    // tópico e o ContextPack coexistem no mesmo prompt.
                    // 6.0.5: no modo fonte, o prompt é só a fonte citada.
                    contextPack = if (sourceQuestionMode) {
                        com.bettertalker.app.data.domain.ContextPack(emptyList(), emptyList())
                    } else {
                        turnContext.pack
                    },
                    blockTitle = if (sourceQuestionMode) null else scopeBlockTitle(),
                    blockMinutes = if (sourceQuestionMode) null else blockMinutes,
                    structural = if (sourceQuestionMode) null else turnContext.structural,
                    oratory = if (sourceQuestionMode) null else turnContext.oratory,
                    contextBlock = if (sourceQuestionMode) null else stableContextBlock,
                    userContextBlock = if (sourceQuestionMode) null else volatileContextBlock,
                    longTextRequest = if (sourceQuestionMode) null else longRequest,
                    sourceQuestionMode = sourceQuestionMode,
                    sourceQuestionBlock = sourceQuestionBlock,
                )
            )
        }
        // Quirk do qwen3.8-27b: para no meio sem pontuação (finish_reason
        // "stop" prematuro). Trunca até a última frase completa — nunca
        // entrega texto quebrado. Só chat geral (oratória/proposta têm schema).
        val text = truncateIfCut(res.text, res.meta.finishReason)
        val truncated = res.meta.finishReason == "length" || text != res.text
        val historyWindow = com.bettertalker.app.data.copilot.effectiveHistoryTurns(history)
        android.util.Log.i(
            "CopilotLLM",
            generationTelemetry(
                route = "chat",
                text = text,
                budget = res.meta.budget,
                finishReason = res.meta.finishReason,
                truncated = truncated,
                thinking = res.meta.thinking,
                attempts = res.meta.attempts,
                        retries = res.meta.retries,
                inputTokens = res.meta.usage?.inputTokens,
                outputTokens = res.meta.usage?.outputTokens,
                cachedTokens = res.meta.usage?.cachedTokens,
                // Métrica do que foi REALMENTE enviado (janela + teto), não
                // do histórico bruto do banco.
                historyTurns = historyWindow.size,
                historyChars = historyWindow.sumOf { it.text.length },
                refsCount = refsCount,
                inventoryChars = inventoryChars,
                focusChars = focusChars,
            ).line(),
        )
        // T1 — gate de alucinação universal (pós-filtro do streaming):
        // confere citações/refs contra o corpus injetado. Não bloqueia: remove
        // só frases claramente sem apoio e anexa o aviso padrão. T1/T3: o
        // corpus do gate cobre TUDO que o prompt injeta — o bloco do dossiê
        // (refs do tópico com texto), os versículos da pergunta e os trechos
        // de publicação da pergunta. Sem o dossiê, citar uma ref do PRÓPRIO
        // tópico dispara o aviso falso "fora dos trechos" (visto no device
        // com "ec 3:11").
        val structuralBibleDocuments = if (sourceQuestionMode) {
            emptyList()
        } else {
            resolveStructuralBibleDocuments(turnContext)
        }
        if (structuralBibleDocuments.isNotEmpty()) {
            android.util.Log.i(
                "CopilotLLM",
                "chat remoto: ${structuralBibleDocuments.size} versículo(s) do S-34 no corpus do verifier",
            )
        }
        val corpus = if (sourceQuestionMode) {
            // O verificador documental recebe apenas as passagens recuperadas.
            // O bloco composto da fonte permanece somente no prompt.
            sourceQuestionVerificationCorpus(
                questionPubs = questionPubs.map { it.passage.text },
                questionVerses = questionVerses.map { it.passage.text },
                bibleChapterVerses = bibleChapterPassage?.verses?.map { it.text }.orEmpty(),
            )
        } else {
            chatVerificationCorpus(
                turnContext = turnContext,
                evidenceContextBlock = effectiveContextBlock,
                documentarySources = questionVerses.mapNotNull { v ->
                    com.bettertalker.app.data.copilot.recoveredDocumentFromPassage(
                        reference = v.passage.ref,
                        text = v.passage.text,
                        documentUnit = v.source,
                    )
                } + questionPubs.mapNotNull { p ->
                    com.bettertalker.app.data.copilot.recoveredDocumentFromPassage(
                        reference = p.passage.ref,
                        text = p.passage.text,
                        documentUnit = p.source,
                    )
                } + structuralBibleDocuments,
                structuralExtras = questionVerseAliases(text) +
                    listOfNotNull(effectiveContextBlock),
            )
        }
        activeDeliveryCorpus = corpus
        activeQuestionRefs = questionVerseAliases(text)
        val outcome = verifyChatTextForDelivery(text, corpus, activeQuestionRefs)
        val verified = outcome.result
        // Nível 0: mede o “antes” (strict) e o “depois” (warn-only) no mesmo
        // turno. O strict shadow NÃO é usado como resposta — só métricas.
        val strictShadow = GroundednessVerifier.verify(text, corpus)
        if (verified.metrics.hasFlags || strictShadow.metrics.hasFlags) {
            val strictChars = strictShadow.text
                .removeSuffix(GroundednessVerifier.REMOVAL_NOTICE).length
            android.util.Log.i(
                "CopilotLLM",
                "verifier chat: flags=${verified.metrics.summary()} " +
                    "flaggedChars=${verified.metrics.flaggedChars} " +
                    "keptChars=${verified.text.length} strictChars=$strictChars",
            )
        }
        // Aviso ÚNICO: substitui o REMOVAL_NOTICE e o citationRevisionNotice.
        // 6.0.5: no modo fonte, sinaliza publicação estranha (ex.: w24.08
        // numa pergunta sobre w17.10) em vez de deixar passar como apoio.
        val sourceDriftNotice = if (sourceQuestionMode) {
            sourceQuestionDriftRefs(
                answer = text,
                allowedEditionKeys = detectedPubRefs.map { it.editionKey }.toSet(),
            ).takeIf { it.isNotEmpty() }?.let { extras ->
                "⚠️ Revise: a resposta citou ${extras.joinToString(", ")}, fora da fonte pedida."
            }
        } else {
            null
        }
        // Aviso ÚNICO: substitui o REMOVAL_NOTICE e o citationRevisionNotice.
        // 6.0.5: no modo fonte, sinaliza publicação estranha (ex.: w24.08
        // numa pergunta sobre w17.10) em vez de deixar passar como apoio.
        val notice = listOfNotNull(outcome.notice, sourceDriftNotice)
            .joinToString("\n\n")
            .ifBlank { null }
        if (notice != null) {
            android.util.Log.w("CopilotLLM", "chat remoto: aviso único do verifier exibido")
        }
        val finalText = if (notice == null) verified.text else verified.text + "\n\n" + notice
        // T3 — dica contextual: insuficiência + acervo com publicações soltas.
        val tip = com.bettertalker.app.data.copilot.contextualScopeTip(
            responseText = verified.text,
            unlinkedPublications = if (verified.text.contains(
                    com.bettertalker.app.data.copilot.INSUFFICIENT_EVIDENCE_MESSAGE
                )
            ) {
                db.attachmentDao().all().count { it.noteId == null && it.status == "ready" }
            } else {
                0
            },
            scopeEmpty = turnContext.pack.contentSources.isEmpty(),
        )
        val withTip = if (tip == null) finalText else finalText + tip
        // #8c (GAP-4): instrução discreta quando a resposta fecha decisões.
        val withInstruction = appendInsertInstruction(withTip, verified.text)
        // #15a: aviso suave quando a resposta veio de rota degradada sem S-34.
        val withS34Notice =
            if (noS34Warning) appendNoS34Warning(withInstruction) else withInstruction
        // #24-fix: fecha órfão de <texto-do-card> sem abridor (o modelo às
        // vezes emite só o fechamento) — o payload persistido fica limpo.
        val persistedText = stripOrphanCardClose(withS34Notice)
        // 1C.2.0: NÃO gravar consenso a partir da resposta do modelo.
        // Tags 〈decisão〉 e frases do Copilot são sugestões até o usuário
        // aceitar explicitamente por card/proposta/estrutura. O caminho de
        // aceite de estrutura continua em applyStructurePlan (explícito).
        val persistedPayload = buildMap {
            put("text", persistedText)
            // C1: "Continuar gerando" usa a meta do texto longo (palavras/
            // réplicas restantes) — sem novo schema, só chaves no payload.
            longRequest?.targetWords?.takeIf { it > 0 }?.let {
                put("targetWords", it.toString())
            }
            longRequest?.targetTurns?.takeIf { it > 0 }?.let {
                put("targetTurns", it.toString())
            }
        }
        post(false, "text", ChatCodec.escMap(persistedPayload), MessageOrigin.COPILOT,
            durationMs = res.meta.durationMs, truncated = truncated, allowCard = allowCard)
        // #15d-escopo: RAG fraco + nota sem anexos indexados + publicação
        // indexada não vinculada → sugere vincular (1× por sessão).
        if (!scopeSuggestionShown) {
            val atts = db.attachmentDao().all()
            val hasNoteAttachments = noteId?.let { nid ->
                atts.any { it.noteId == nid && it.indexed }
            } ?: false
            val hasUnlinkedIndexed = atts.any { it.indexed && it.noteId.isNullOrBlank() }
            if (shouldSuggestScope(
                    turnContext.pack.relevantCount,
                    hasNoteAttachments = hasNoteAttachments,
                    hasUnlinkedIndexed = hasUnlinkedIndexed,
                )
            ) {
                scopeSuggestionShown = true
                _scopeSuggestion.value = true
            }
        }
    }

    /**
     * 3.4: histórico do fio ÚNICO da nota. Cada turno leva o rótulo do foco
     * em que foi produzido; trocar de foco não remove turnos.
     */
    private suspend fun conversationTurnsScoped(): List<ChatTurn> {
        val nid = noteId ?: return emptyList()
        // Fase 1 (contexto fiel): histórico no nível da NOTA, não filtrado
        // pela seção. Trocar de escopo não perde a pergunta anterior; cada
        // turno leva o rótulo do foco em que foi produzido.
        val titles = db.speechSectionDao().forNote(nid).associate { it.id to it.title }
        return db.chatDao().all(nid).mapNotNull { e ->
            // Payload legível, nunca o nome do kind. P3: histórico ativo só
            // reutiliza texto proveniente do contrato central.
            val raw = com.bettertalker.app.data.copilot.readableChatTurn(e.kind, e.payload)
            val eligible = if (!e.fromMe && e.kind == "text") {
                historyTextFor(e.id, raw, e.fromMe)
            } else {
                raw
            }
            // 1C.1: listas longas do Copilot (ex.: ideias no caminho remoto)
            // preservam os itens numerados; o truncamento cego perderia o 2º.
            val t = if (!e.fromMe && e.kind == "text") {
                com.bettertalker.app.data.copilot.compactAssistantListForHistory(eligible)
            } else {
                eligible
            }
            if (t.isBlank()) null else ChatTurn(
                e.fromMe,
                com.bettertalker.app.data.copilot.labelChatTurn(
                    t, e.sectionId, e.sectionId?.let { titles[it] }
                ),
            )
        }
    }

    // ---------- Fase 18 BLOCO B: proposta / verificação / aceite ----------

    /**
     * Proposta em exibição: o que o modelo sugeriu, sobre qual foco, com
     * verificação opcional e aviso de resultado. Nunca aplicada sem aceite.
     */
    data class ProposalUi(
        val proposal: CopilotEditProposal,
        val focusText: String,
        /**
         * T2 (Bug #14): quando o foco é o título de uma seção, a proposta é
         * aplicada NA SEÇÃO (contentHtml) — o título nunca existe no richHtml
         * da nota. Null = caminho legado (nota/seleção).
         */
        val sectionId: String? = null,
        /** FNV-1a do bloco da seção na geração (stale real na aceitação). */
        val sectionBaseHash: String? = null,
        val verification: TextVerification? = null,
        val verifying: Boolean = false,
        val notice: String? = null,
        val applied: Boolean = false,
        /**
         * #26-fix: contentHtml da seção na GERAÇÃO — define o rótulo do
         * botão primário ("Usar este texto" × "Adicionar ao final").
         * Vazio no caminho da nota (sem seção).
         */
        val sectionContentHtml: String = "",
        /** Fase 2: id da mensagem-summary no chat (gate do “Sim”). */
        val proposalMessageId: String? = null,
    )

    private val _proposal = MutableStateFlow<ProposalUi?>(null)
    val proposal = _proposal.asStateFlow()

    /**
     * FALTA-2: proposta de ESTRUTURA da seção (coexiste com `ProposalUi`,
     * que é de TEXTO). O plano vem do `OutlineProposer`; o aceite escreve
     * objetivo/minutes/refs/abordagem na seção. Estados: pendente
     * (`applied=false`, `notice=null`) → `applied=true` | `notice="..."`.
     * Sem enum novo — mesmo padrão de `ProposalUi`.
     */
    data class StructureProposalUi(
        val id: String,
        val noteId: String,
        val sectionId: String,
        /** Proposta integral (para revalidar no aceite). */
        val proposal: OutlineProposal,
        /** Plano da seção focada (conteúdo revisável). */
        val plan: SectionPlan,
        /** O que a IA propõe, em 1-2 frases (vira abordagem no aceite). */
        val summary: String,
        /** FNV-1a do bloco da seção na criação (stale real na aceitação). */
        val sectionBaseHash: String,
        /** Criada sem refs na origem — o aceite revalida com a regra relaxada. */
        val allowEmptyRefs: Boolean = false,
        val applied: Boolean = false,
        val notice: String? = null,
    )

    private val _structureProposal = MutableStateFlow<StructureProposalUi?>(null)
    val structureProposal: StateFlow<StructureProposalUi?> = _structureProposal.asStateFlow()

    /**
     * F5b (Modo C): proposta de NOTA INTEIRA a partir de texto colado numa
     * seção ("estruturar como esboço"). Substitui as seções da nota via
     * `OutlineImportService.persist` com confirmação. Estados: pendente
     * (`applied=false`, `notice=null`) → `applied=true` | `notice="..."`.
     */
    data class NoteStructureProposalUi(
        val id: String,
        val noteId: String,
        val title: String,
        val summary: String,
        val totalMinutes: Int,
        val sections: List<SectionPlan>,
        /** Sinais do PublicationDetector (informativo no cartão). */
        val hints: List<String> = emptyList(),
        /** Nº de seções atuais da nota na criação (aviso de substituição). */
        val currentSectionCount: Int = 0,
        /** FNV-1a da nota (título + seções) na criação (stale real no aceite). */
        val noteBaseHash: String,
        /** #8f gera com a regra de refs relaxada — o aceite revalida igual. */
        val allowEmptyRefs: Boolean = false,
        val applied: Boolean = false,
        val notice: String? = null,
    )

    private val _noteStructureProposal = MutableStateFlow<NoteStructureProposalUi?>(null)
    val noteStructureProposal: StateFlow<NoteStructureProposalUi?> =
        _noteStructureProposal.asStateFlow()

    // #15d-escopo: sugestão de vincular publicações (RAG fraco + nota sem
    // anexos indexados + publicação indexada não vinculada). 1× por sessão.
    private val _scopeSuggestion = MutableStateFlow(false)
    val scopeSuggestion: StateFlow<Boolean> = _scopeSuggestion.asStateFlow()
    private var scopeSuggestionShown = false

    /** #15d-escopo: "Agora não" — fecha e não reaparece nesta sessão. */
    fun dismissScopeSuggestion() {
        _scopeSuggestion.value = false
    }

    /**
     * F5d (Modo B): até 3 propostas de ângulo (DOCTRINAL/PRACTICAL/NARRATIVE)
     * para um discurso do zero ("me dá opções para X"). `chosen` = id da
     * escolhida; ao escolher, uma `NoteStructureProposalUi` é criada (reuso
     * do #5b) e o card fica resolvido (sem mais botões).
     */
    data class MultiProposalUi(
        val id: String,
        val theme: String,
        val proposals: List<OutlineProposal>,
        val chosen: String? = null,
        val notice: String? = null,
    )

    private val _multiProposal = MutableStateFlow<MultiProposalUi?>(null)
    val multiProposal: StateFlow<MultiProposalUi?> = _multiProposal.asStateFlow()

    /** Snapshots para Desfazer após aceite (nota ou seção). Volátil, cap 50. */
    private sealed interface ProposalSnapshot {
        data class Note(val html: String, val md: String) : ProposalSnapshot
        data class Section(val entity: SpeechSectionEntity) : ProposalSnapshot
    }

    private val proposalUndo = ArrayDeque<ProposalSnapshot>()

    val canUndoProposal: Boolean get() = proposalUndo.isNotEmpty()

    // ---------- T2 (Anexar do acervo): publicações no chat ----------

    /** Publicações do acervo (todas; o sheet filtra por busca). */
    val publications = db.attachmentDao().observe()

    /** Nota atual (para o badge "Nesta nota" e o relink). */
    val currentNoteId: String? get() = noteId

    /**
     * Vincula/desvincula uma publicação do acervo à nota atual.
     * [targetNoteId] null = desvincular.
     */
    fun linkPublication(attachmentId: String, targetNoteId: String?) {
        viewModelScope.launch {
            try {
                com.bettertalker.app.data.repo.LibraryRepository(app, db)
                    .linkToNote(attachmentId, targetNoteId)
                postText(if (targetNoteId != null) "Vinculado ✓. Já posso citar." else "Desvinculado.")
            } catch (_: Exception) {
                postText("Não consegui atualizar o vínculo agora.")
            }
        }
    }

    /** Retenta o registro de um download falho (sheet do acervo). */
    fun retryRegisterPublication(attachmentId: String) {
        viewModelScope.launch {
            if (!com.bettertalker.app.data.repo.LibraryRepository(app, db)
                    .retryRegister(attachmentId)
            ) {
                postText("Sem download para retentar. Baixe de novo pela Biblioteca.")
            }
        }
    }

    /** Texto em foco agora (push > seleção > bloco > discurso). Mesma regra do send(). */
    private suspend fun currentFocusText(): String {
        // #14-fix: em WHOLE só o corpo da nota vale (sem bloco/seleção).
        val (effBlock, effSel) = effectiveFocusFields(
            whole = _focusMode.value == FocusMode.WHOLE,
            activeBlockTitle = _activeBlockTitle.value,
            selection = _selection.value,
        )
        return pushedFirstFocus(
            pushedTitle = pushedSectionTitle(),
            selection = effSel,
            activeBlockTitle = effBlock,
            noteBody = _noteBody.value.take(2000),
        )
    }

    /**
     * #26-fix-b: texto atual do clipboard do sistema (null quando vazio ou
     * indisponível) — alimenta a detecção real de "material colado".
     */
    private fun currentClipboardText(): String? {
        val cm = app.getSystemService(android.content.Context.CLIPBOARD_SERVICE)
            as? android.content.ClipboardManager ?: return null
        val clip = cm.primaryClip ?: return null
        if (clip.itemCount == 0) return null
        return clip.getItemAt(0)?.coerceToText(app)?.toString()
    }

    /**
     * Título da seção empurrada pelo editor (null = sem push ou seção
     * removida). Usado para unificar o foco: push manda sobre os canais
     * legados (seleção/bloco). Pura a consulta à parte do DAO.
     */
    private suspend fun pushedSectionTitle(): String? {
        val sectionId = _pushedContext?.sectionId ?: return null
        return db.speechSectionDao().get(sectionId)?.title?.takeIf { it.isNotBlank() }
    }

    /**
     * T2 (Bug #14): seção cujo título é o foco atual (null = foco de
     * nota/seleção). Só considera foco vindo de `_activeBlockTitle`.
     */
    private suspend fun sectionForFocus(focus: String): SpeechSectionEntity? {
        val nid = noteId ?: return null
        if (focus.isBlank() || focus != _activeBlockTitle.value) return null
        return db.speechSectionDao().forNote(nid).firstOrNull { it.title == focus }
    }

    /** Brief: mensagem do usuário anterior à resposta (ou a própria resposta). */
    private suspend fun briefFor(messageId: String): String {
        val nid = noteId ?: return ""
        val all = db.chatDao().all(nid)
        val idx = all.indexOfFirst { it.id == messageId }
        if (idx <= 0) return ""
        for (i in idx - 1 downTo 0) {
            val e = all[i]
            if (!e.fromMe) continue
            val t = ChatCodec.unescMap(e.payload)["text"].orEmpty()
            if (t.isNotBlank()) return t
        }
        return ""
    }

    /**
     * Cria proposta a partir de uma resposta do chat (§21). Modo DELETE é
     * local e determinístico (sem LLM); demais modos exigem chave BYOD.
     * Nunca insere direto no editor.
     */
    /**
     * Publica o summary legível da proposta no chat e devolve o id da
     * mensagem. O card continua sendo a UI; o summary é o que entra no
     * histórico/prompt e habilita o “Sim”.
     */
    private suspend fun installProposal(ui: ProposalUi): ProposalUi {
        val sectionTitle = ui.sectionId?.let { db.speechSectionDao().get(it)?.title }
        val summary = proposalSummaryText(sectionTitle, ui.proposal.explanation)
        val messageId = post(
            false,
            "text",
            ChatCodec.escMap(mapOf("text" to summary)),
        )
        return ui.copy(proposalMessageId = messageId)
    }

    fun createProposal(messageId: String, mode: EditProposalMode = EditProposalMode.IMPROVE) {
        if (noteId == null || _chatBusy.value) return
        viewModelScope.launch {
            _chatBusy.value = true
            try {
                val focus = currentFocusText()
                if (focus.isBlank()) {
                    postText("Selecione um trecho ou abra um bloco para propor uma alteração.")
                    return@launch
                }
                // T2 (Bug #14): foco por título de seção → proposta aplica na
                // seção; guarda o id + hash do bloco para o stale real.
                val section = sectionForFocus(focus)
                val secId = section?.id
                val secHash = section?.let {
                    hashText(sectionProposalBlock(it.title, it.contentHtml))
                }
                val blocks = listOf(EditBlock("focus", focus))
                if (mode == EditProposalMode.DELETE) {
                    when (val r = parseEditProposal("", blocks, "focus", mode)) {
                        is com.bettertalker.app.data.edit.ParseResult.Ok ->
                            _proposal.value = installProposal(ProposalUi(
                                r.proposal, focus, sectionId = secId, sectionBaseHash = secHash,
                                sectionContentHtml = section?.contentHtml.orEmpty(),
                            ))
                        else -> postText("Não consegui montar a proposta agora. Tente novamente.")
                    }
                    return@launch
                }
                // Provider remoto (DeepSeek) + sua chave.
                val remote = providerSource.resolveRemote(settings, app)
                if (!providerSource.useRemoteRoute(remote)) {
                    postText("Configure a chave de IA na tela Modelo IA para gerar propostas.")
                    return@launch
                }
                val brief = briefFor(messageId)
                val history = conversationTurnsScoped()
                val proposalMinutes = lastDossier?.currentSection?.minutes
                val turnContext = buildTurnFor(
                    brief.ifBlank { focus }, inferIntent(brief.ifBlank { focus }, false).trainingCategory,
                    history, history.none { it.fromMe }, focus, proposalMinutes)
                _chatEvidence.value = turnContext.evidence
                android.util.Log.e("CopilotLLM", "proposal context ok focus=" + focus.length)
                val provider = providerSource.createFor(remote, app)
                val proposalBudget = OutputBudget.proposal(
                    focusChars = focus.length,
                    operations = 1 + focus.length / 6000,
                )
                // HTTP fora da Main (§50), igual ao answerRemote.
                val res = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                    provider.generate(LlmRequest(
                        text = focus,
                        action = com.bettertalker.app.data.llm.LlmAction.CHAT,
                        message = brief.ifBlank { focus },
                        history = history,
                        isFirstMessage = false,
                        contextPack = turnContext.pack,
                        blockTitle = scopeBlockTitle(),
                        blockMinutes = proposalMinutes,
                        responseFormat = ResponseFormat.EDIT_PROPOSAL,
                        editMode = mode,
                        brief = brief,
                        // C1: orçamento pelo tamanho do foco + nº estimado de
                        // operações; retry por length até 4.096.
                        maxOutputTokens = proposalBudget,
                        maxOutputTokensCap = OutputBudget.PROPOSAL_MAX,
                        // F2b: dossiê do último send() (a proposta nasce do turno).
                        // F5c: dedupe da ORIENTAÇÃO DO ORADOR (igual ao send()).
                        contextBlock = contextBlockWithPractice(
                            dossier = lastDossier,
                            includeSpeakerNote = dossierSpeakerNoteIncluded(turnContext.structural),
                        ),
                    ))
                }
                android.util.Log.e("CopilotLLM", "proposal generated len=" + res.text.length +
                    " offline=" + res.meta.offline)
                val proposalCut = res.meta.finishReason == "length"
                android.util.Log.i(
                    "CopilotLLM",
                    generationTelemetry(
                        route = "proposal",
                        text = res.text,
                        budget = res.meta.budget,
                        finishReason = res.meta.finishReason,
                        truncated = proposalCut,
                        thinking = res.meta.thinking,
                        attempts = res.meta.attempts,
                        retries = res.meta.retries,
                    ).line(),
                )
                if (proposalCut) {
                    postText(
                        "A proposta foi cortada pelo limite de tokens. " +
                            "Tente gerar novamente ou reduza o trecho em foco."
                    )
                    return@launch
                }
                when (val r = parseEditProposal(res.text, blocks, "focus", mode)) {
                    is com.bettertalker.app.data.edit.ParseResult.Ok ->
                        _proposal.value = installProposal(ProposalUi(
                            r.proposal, focus, sectionId = secId, sectionBaseHash = secHash,
                            sectionContentHtml = section?.contentHtml.orEmpty(),
                        ))
                    is com.bettertalker.app.data.edit.ParseResult.Invalid -> {
                        android.util.Log.e("CopilotLLM", "proposal parse invalid reason=" + r.reason)
                        postText("A resposta do modelo veio em formato inválido. Tente gerar novamente.")
                    }
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                _runState.value = ChatRunState.Cancelled()
                throw e
            } catch (e: Exception) {
                android.util.Log.e("CopilotLLM", "proposal failed " + e.javaClass.simpleName +
                    " code=" + (e as? com.bettertalker.app.data.llm.ProviderError)?.code)
                postText(friendlyChatError(e))
            } finally {
                _chatBusy.value = false
            }
        }
    }

    /** Retrieval para o verificador (Room, escopo por discurso). */
    private suspend fun verifyRetrieve(
        query: String,
        training: Boolean
    ): List<com.bettertalker.app.data.domain.RetrievalCandidate> {
        val cited = refScope()
        val scope = noteScope(cited.keys.toList())
        return if (training) {
            com.bettertalker.app.data.repo.RoomTrainingRepository(
                db.passageDao(), db.attachmentDao())
                .retrieveTraining(query, null, scope, 3).hits
        } else {
            com.bettertalker.app.data.repo.RoomRetrievalRepository(
                db.passageDao(), db.attachmentDao())
                .retrieve(query, scope, 5).hits
        }
    }

    /** Verifica a proposta (F6): claims → evidência → 4 estados. */
    fun verifyProposal() {
        val ui = _proposal.value ?: return
        if (ui.verifying) return
        viewModelScope.launch {
            _proposal.value = ui.copy(verifying = true, notice = null)
            try {
                val after = renderAfterText(ui.proposal, ui.focusText)
                val v = verifyText(after, blockId = null, scopeKey = noteId ?: "",
                    retrieve = ::verifyRetrieve)
                _proposal.value = _proposal.value?.copy(verification = v, verifying = false)
            } catch (_: Exception) {
                _proposal.value = _proposal.value?.copy(verifying = false,
                    notice = "Não foi possível verificar agora (acervo indisponível). Tente novamente.")
            }
        }
    }

    /**
     * Aceita a proposta (§22-23): revalida contra o estado atual (stale
     * bloqueia), aplica atomicamente e guarda snapshot para Desfazer.
     *
     * T2 (Bug #14): proposta nascida com foco em SEÇÃO (título) é aplicada na
     * seção (contentHtml) — o título nunca está no richHtml da nota, então o
     * caminho antigo caía em "Proposta obsoleta" para sempre. O stale continua
     * via FNV-1a (hash do bloco da seção capturado na geração).
     *
     * #26-fix: na seção, o botão primário ADICIONA o texto proposto (seção
     * vazia usa direto; com conteúdo, antigo + "\n\n" + proposto). O
     * `forceReplace` (⋯ "Substituir a seção") mantém o comportamento clássico
     * — resultado completo das operações.
     */
    fun acceptProposal(forceReplace: Boolean = false) {
        val ui = _proposal.value ?: return
        if (ui.applied) return
        viewModelScope.launch { acceptProposalNow(ui, forceReplace) }
    }

    /**
     * Núcleo do aceite, compartilhado pelo botão e pelo "Sim" do chat.
     * Retorna true somente quando aplicou de fato (stale/inválida = false).
     */
    private suspend fun acceptProposalNow(ui: ProposalUi, forceReplace: Boolean): Boolean {
        if (ui.applied) return false
        val nid = noteId ?: return false
        // ---- T2 (#14): foco em seção → aplica na seção ----
        if (ui.sectionId != null) {
            val section = db.speechSectionDao().get(ui.sectionId)
            if (section == null) {
                _proposal.value = ui.copy(
                    notice = "Proposta obsoleta: o bloco mudou depois da geração. Gere novamente.")
                return false
            }
            val block = sectionProposalBlock(section.title, section.contentHtml)
            if (ui.sectionBaseHash != null && hashText(block) != ui.sectionBaseHash) {
                _proposal.value = ui.copy(
                    notice = "Proposta obsoleta: o bloco mudou depois da geração. Gere novamente.")
                return false
            }
            if (validateEditProposal(listOf(EditBlock("focus", ui.focusText)), ui.proposal)
                !is com.bettertalker.app.data.edit.ValidationResult.Ok
            ) {
                _proposal.value = ui.copy(notice = "Proposta inválida para o estado atual. Gere novamente.")
                return false
            }
            val fullContent = applyProposalToSectionBlock(
                section.title, section.contentHtml, ui.focusText, ui.proposal
            )
            if (fullContent == null) {
                _proposal.value = ui.copy(
                    notice = "Proposta obsoleta: o bloco mudou depois da geração. Gere novamente.")
                return false
            }
            // #26-fix: append adaptativo — o trecho proposto (delta das
            // ops, sem marcadores) é SOMADO à seção; "Substituir a seção"
            // aplica o resultado completo (comportamento clássico).
            val proposed = stripInternalTags(proposedAdditionContent(ui.proposal))
            val newContent = proposalApplyContent(
                oldContentHtml = section.contentHtml,
                proposedContentHtml = proposed,
                fullContentHtml = fullContent,
                forceReplace = forceReplace,
            )
            proposalUndo.addLast(ProposalSnapshot.Section(section))
            if (proposalUndo.size > 50) proposalUndo.removeFirst()
            db.speechSectionDao().upsert(
                section.copy(contentHtml = newContent, updatedAt = System.currentTimeMillis())
            )
            _proposal.value = appliedProposalUi(ui)
            postProposalApplied()
            return true
        }
        // ---- caminho da nota (seleção/corpo) ----
        val note = db.noteDao().get(nid) ?: run {
            _proposal.value = ui.copy(notice = "Proposta inválida para o estado atual. Gere novamente.")
            return false
        }
        val curPlain = stripHtmlToText(note.richHtml)
        // Stale: o foco não está mais no texto atual.
        if (!curPlain.contains(ui.focusText)) {
            _proposal.value = ui.copy(
                notice = "Proposta obsoleta: o bloco mudou depois da geração. Gere novamente.")
            return false
        }
        if (validateEditProposal(listOf(EditBlock("focus", ui.focusText)), ui.proposal)
            !is com.bettertalker.app.data.edit.ValidationResult.Ok
        ) {
            _proposal.value = ui.copy(notice = "Proposta inválida para o estado atual. Gere novamente.")
            return false
        }
        val applied = applyProposalOps(note.richHtml, note.mdText, ui.focusText, ui.proposal)
        if (applied == null) {
            _proposal.value = ui.copy(
                notice = "Proposta obsoleta: o bloco mudou depois da geração. Gere novamente.")
            return false
        }
        proposalUndo.addLast(ProposalSnapshot.Note(note.richHtml, note.mdText))
        if (proposalUndo.size > 50) proposalUndo.removeFirst()
        // #19-fix-a2: o aceite não persiste marcadores internos (mesmo fix do section path).
        notes.save(nid, note.title, applied.second, stripInternalTags(applied.first),
            note.folderId, note.colorArgb, note.pinned)
        _proposal.value = appliedProposalUi(ui)
        postProposalApplied()
        return true
    }

    private suspend fun postProposalApplied() {
        CardMetrics.proposalUsed("ORATORY")
        post(
            false,
            "text",
            ChatCodec.escMap(mapOf("text" to "Proposta aplicada. Você pode desfazer.")),
        )
    }

    /** Desfaz o último aceite (snapshot pré-apply — nota ou seção). */
    fun undoProposal() {
        val nid = noteId ?: return
        val snap = proposalUndo.removeLastOrNull() ?: return
        viewModelScope.launch {
            when (snap) {
                is ProposalSnapshot.Section -> {
                    // T2 (#14): restaura o contentHtml da seção.
                    db.speechSectionDao().upsert(snap.entity)
                }
                is ProposalSnapshot.Note -> {
                    val note = db.noteDao().get(nid) ?: return@launch
                    notes.save(nid, note.title, snap.md, snap.html,
                        note.folderId, note.colorArgb, note.pinned)
                }
            }
            _proposal.value = _proposal.value?.copy(notice = "Proposta desfeita.", applied = false)
        }
    }

    /** Rejeita: editor intacto, conversa continua. */
    fun rejectProposal() {
        val ui = _proposal.value ?: return
        if (ui.applied) {
            // "Fechar" o card já aplicado não é rejeição.
            _proposal.value = null
            return
        }
        viewModelScope.launch { rejectProposalNow(ui) }
    }

    private suspend fun rejectProposalNow(ui: ProposalUi) {
        _proposal.value = null
        post(
            false,
            "text",
            ChatCodec.escMap(mapOf("text" to "Proposta rejeitada.")),
        )
    }

    /**
     * FALTA-2: gera a estrutura da seção em foco via `OutlineGenerator`
     * (1 chamada, escopo por seção; refs da própria seção como âncoras).
     * Sem chave remota → orienta configurar (mesmo padrão da oratória).
     * Proposta válida vira `StructureProposalUi` + anúncio no escopo.
     */
    private suspend fun proposeStructureFor(target: DraftTarget?) {
        detachStructuredProgress()
        val sectionId = (target as? DraftTarget.Section)?.sectionId
        if (sectionId == null) {
            postText(structureTargetError(target) ?: STRUCTURE_NEEDS_SECTION_MESSAGE)
            return
        }
        val section = guideSections.value.firstOrNull { it.id == sectionId }
            ?: db.speechSectionDao().get(sectionId)?.toDomain()
        if (section == null) {
            postText("Não achei a seção em foco. Reabra o tópico no editor.")
            return
        }
        val remote = providerSource.resolveRemote(settings, app)
        if (!providerSource.useRemoteRoute(remote)) {
            postText("Configure a chave de IA na tela Modelo IA para gerar esta parte.")
            return
        }
        val principles = dossierProvider?.invoke(DraftTarget.Section(sectionId))
            ?.methodPrinciples.orEmpty()
        // E2E: refs do #3c vêm também dos sub-pontos (é onde o esboço as
        // guarda); a seção só costuma ter refs depois de um aceite anterior.
        val subPoints = db.subPointDao().forSection(sectionId).map { it.toDomain() }
        val generator = com.bettertalker.app.data.planning.OutlineGeneratorImpl(
            providerSource.createFor(remote, app)
        )
        val request = buildStructureRequest(section, principles, subPoints = subPoints)
        // Refs vazias no request: o prompt manda o LLM não inventar — validar
        // com a regra relaxada (paridade com o #8f), senão o gate de refs
        // do validador derruba por design ("veio incompleta" enganoso).
        val allowEmptyRefs = request.bibleRefs.isEmpty()
        val proposal = try {
            generator.generate(request)
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e // D6: não engolir cancelamento
        } catch (_: Exception) {
            null
        }
        if (proposal == null) {
            postText("Não consegui gerar a estrutura. Tente novamente.")
            return
        }
        val validation = com.bettertalker.app.domain.planning.OutlineProposalValidator
            .validate(proposal, allowEmptyRefs = allowEmptyRefs)
        if (validation is com.bettertalker.app.domain.planning.ValidationResult.Invalid) {
            android.util.Log.w(
                "CopilotLLM",
                "estrutura inválida: errors=${validation.errors} " +
                    "requestRefs=${request.bibleRefs.size} " +
                    "sectionRefs=${proposal.sections.map { it.bibleRefs.size }} " +
                    "sections=${proposal.sections.size}",
            )
            postText(structureFailureMessage(hasRefs = !allowEmptyRefs))
            return
        }
        val plan = pickSectionPlan(proposal, section.title)
        if (plan == null) {
            postText("A estrutura veio sem seções. Tente novamente.")
            return
        }
        _structureProposal.value = StructureProposalUi(
            id = newId("sprop"),
            noteId = section.noteId,
            sectionId = sectionId,
            proposal = proposal,
            plan = plan,
            summary = proposal.summary,
            sectionBaseHash = hashText(sectionProposalBlock(section.title, section.contentHtml)),
            allowEmptyRefs = allowEmptyRefs,
        )
        post(
            false,
            "text",
            ChatCodec.escMap(mapOf("text" to "— Estrutura proposta para ${section.title} —")),
        )
    }

    /**
     * 1C.2.1B1: aceita a estrutura — revalida, barra stale por hash, aplica
     * objetivo/minutes/refs/abordagem e grava a decisão explícita
     * (`STRUCTURE_ACCEPT`) na MESMA transação. A UI só marca `applied=true`
     * depois que a transação termina; falha não anuncia memorização.
     */
    fun acceptStructureProposal() {
        val ui = _structureProposal.value ?: return
        if (ui.applied) return
        if (!structureAcceptInFlight.compareAndSet(false, true)) return
        viewModelScope.launch {
            try {
                val result = structureAcceptService.accept(
                    request = StructureAcceptRequest(
                        proposalId = ui.id,
                        noteId = ui.noteId,
                        sectionId = ui.sectionId,
                        proposal = ui.proposal,
                        plan = ui.plan,
                        summary = ui.summary,
                        sectionBaseHash = ui.sectionBaseHash,
                        allowEmptyRefs = ui.allowEmptyRefs,
                    ),
                    now = System.currentTimeMillis(),
                )
                updateStructureProposal(ui.id) { current ->
                    result.toStructureProposalUi(current)
                }
                if (result is StructureAcceptResult.Applied) {
                    // A B1 já foi concluída; qualquer falha na descoberta do
                    // relacionamento não pode transformar o aceite em erro.
                    try {
                        offerDecisionSupersession(result.decision)
                    } catch (e: kotlinx.coroutines.CancellationException) {
                        throw e
                    } catch (_: Exception) {
                        // Sem pergunta; a decisão recém-aceita permanece.
                    }
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (_: Exception) {
                updateStructureProposal(ui.id) { current ->
                    structureAcceptFailure(current)
                }
            } finally {
                structureAcceptInFlight.set(false)
            }
        }
    }

    /** Rejeita a estrutura: só marca a UI, nada é escrito. */
    fun rejectStructureProposal() {
        val ui = _structureProposal.value ?: return
        // Não deixa uma rejeição competir com um aceite já em andamento.
        if (structureAcceptInFlight.get()) return
        _structureProposal.value = rejectedStructureProposal(ui)
    }

    /** Atualiza o cartão somente se ainda for a mesma proposta. */
    private fun updateStructureProposal(
        proposalId: String,
        update: (StructureProposalUi) -> StructureProposalUi,
    ) {
        val current = _structureProposal.value ?: return
        if (current.id != proposalId) return
        _structureProposal.value = update(current)
    }

    // ---------- 1C.2.1B2C: confirmação de substituição de decisão ----------

    private suspend fun offerDecisionSupersession(newDecision: DecisionRecord) {
        if (decisionSupersessionInFlight.get()) return
        if (_decisionSupersessionPrompt.value != null) return
        val prompt = decisionSupersessionService.findPrompt(newDecision) ?: return
        if (!decisionSupersessionSession.shouldOffer(prompt)) return
        _decisionSupersessionPrompt.compareAndSet(null, prompt)
    }

    /** Mantém as duas; a escolha não é persistida nesta etapa. */
    fun keepBothDecisionSupersession() {
        dismissDecisionSupersession()
    }

    /** "Agora não"/fechar: nenhuma escrita; os dois registros continuam. */
    fun cancelDecisionSupersession() {
        dismissDecisionSupersession()
    }

    private fun dismissDecisionSupersession() {
        val prompt = _decisionSupersessionPrompt.value ?: return
        if (prompt.isSubmitting) return
        decisionSupersessionSession.suppress(prompt)
        _decisionSupersessionPrompt.value = null
    }

    /** Fecha a mensagem final depois de sucesso/erro terminal. */
    fun dismissDecisionSupersessionOutcome() {
        dismissDecisionSupersession()
    }

    fun confirmDecisionSupersession() {
        val prompt = _decisionSupersessionPrompt.value ?: return
        if (prompt.isSubmitting) return
        if (prompt.outcome != null && !prompt.canRetry()) return
        if (!decisionSupersessionInFlight.compareAndSet(false, true)) return
        _decisionSupersessionPrompt.value = prompt.startSubmission()
        viewModelScope.launch {
            try {
                val result = decisionSupersessionService.confirm(prompt)
                updateDecisionSupersessionPrompt(prompt.confirmationId) {
                    it.withResult(result)
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (_: Exception) {
                updateDecisionSupersessionPrompt(prompt.confirmationId) {
                    it.withUnexpectedError()
                }
            } finally {
                decisionSupersessionInFlight.set(false)
            }
        }
    }

    fun refreshDecisionSupersession() {
        val prompt = _decisionSupersessionPrompt.value ?: return
        if (prompt.isSubmitting || !prompt.canRefresh()) return
        if (!decisionSupersessionInFlight.compareAndSet(false, true)) return
        _decisionSupersessionPrompt.value = prompt.startSubmission()
        viewModelScope.launch {
            try {
                val refreshed = decisionSupersessionService.refresh(prompt)
                updateDecisionSupersessionPrompt(prompt.confirmationId) { current ->
                    if (refreshed == null) {
                        current.withRefreshUnavailable()
                    } else {
                        refreshed
                    }
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (_: Exception) {
                updateDecisionSupersessionPrompt(prompt.confirmationId) {
                    it.withUnexpectedError()
                }
            } finally {
                decisionSupersessionInFlight.set(false)
            }
        }
    }

    private fun updateDecisionSupersessionPrompt(
        confirmationId: String,
        update: (DecisionSupersessionPrompt) -> DecisionSupersessionPrompt,
    ) {
        val current = _decisionSupersessionPrompt.value ?: return
        if (current.confirmationId != confirmationId) return
        _decisionSupersessionPrompt.value = update(current)
    }

    // ---------- F5b (Modo C): estruturar texto colado de publicação ----------

    /**
     * Fase A — aplica na nota atual o MESMO plano do FAB:
     * TALK = Intro + BODY + Conclusão; DEMO = 1 BODY. Atualiza o tipo da nota
     * (MINISTRY_TALK/MINISTRY_PART/…) para o draft usar a persona correta.
     * Não chama o LLM: a estrutura já veio determinística do plano — o que
     * elimina a divergência de cards entre FAB e Editor.
     */
    private suspend fun applyVmPastePlan(plan: PastePlan) {
        val nid = noteId
        if (nid == null) {
            postText(STRUCTURE_PASTED_NEEDS_SECTION_MESSAGE)
            return
        }
        val now = System.currentTimeMillis()
        val existing = db.speechSectionDao().forNote(nid)
        // Nota vazia (empty state do Editor): cria os cards do plano inteiro
        // (Intro/BODY/Conclusão). Nota que já tem estrutura: anexa só o corpo
        // da parte — não duplica abertura/fechamento existentes.
        val toApply = if (existing.isEmpty()) {
            plan.sections
        } else {
            plan.sections.filter { it.role == SectionRole.BODY }
        }
        var order = (existing.maxOfOrNull { it.order } ?: -1) + 1
        toApply.forEach { s ->
            db.speechSectionDao().upsert(
                SpeechSection(
                    id = newId("sec"),
                    noteId = nid,
                    order = order++,
                    role = s.role,
                    title = s.title.ifBlank { "Corpo" },
                    minutes = s.minutes,
                    contentHtml = s.contentHtml,
                    bibleRefs = s.bibleRefs,
                    publicationRefs = s.publicationRefs,
                    methodPrinciple = null,
                    createdAt = now,
                    updatedAt = now,
                ).toEntity()
            )
        }
        db.noteDao().get(nid)?.let { note ->
            // Paridade com o FAB: nota nova ("Nova nota"/vazia) recebe o
            // título do plano ("Cultivando o interesse (4 min)"). Notas com
            // título real são preservadas.
            val placeholder = note.title.isBlank() ||
                note.title == "Nova nota" || note.title == "Sem título"
            val title = if (placeholder) plan.noteTitle else note.title
            if (note.discourseType != plan.discourseType.name || note.title != title) {
                db.noteDao().upsert(
                    note.copy(discourseType = plan.discourseType.name, title = title)
                )
            }
        }
        val base = if (existing.isEmpty()) {
            plan.notice ?: "Material V&M reconhecido."
        } else {
            val bodyTitle = toApply.firstOrNull { it.role == SectionRole.BODY }?.title
                ?: plan.noteTitle
            "Parte adicionada à nota: $bodyTitle."
        }
        // Princípio de mentoria: os cards já existem; a IA orienta sob demanda
        // e só escreve quando o usuário pedir (nada de geração automática).
        postText(
            "$base\n\nPeça ao Copilot para orientar a preparação — " +
                "o texto só é escrito quando você pedir."
        )
    }

    /**
     * F5b (Modo C): divide o texto colado na seção em foco num esboço de
     * nota inteira. Gatilho determinístico; a IA só estrutura o conteúdo
     * (nunca inventa refs — o request leva as refs extraídas do texto).
     */
    private suspend fun structureFromPasted(
        target: DraftTarget?,
        materialNature: String? = null,
    ) {
        detachStructuredProgress()
        val targetError = structurePastedTargetError(target)
        if (targetError != null) {
            postText(targetError)
            return
        }
        val sectionId = (target as DraftTarget.Section).sectionId
        val section = guideSections.value.firstOrNull { it.id == sectionId }
            ?: db.speechSectionDao().get(sectionId)?.toDomain()
        if (section == null) {
            postText("Não achei a seção em foco. Reabra o tópico no editor.")
            return
        }
        val sourceText = htmlToPlainText(section.contentHtml).trim()
        structurePastedEmptyError(sourceText)?.let {
            postText(it)
            return
        }
        val signal = PublicationDetector.looksLikePublication(sourceText)
        val nid = noteId
        if (nid == null) {
            postText(STRUCTURE_PASTED_NEEDS_SECTION_MESSAGE)
            return
        }
        val remote = providerSource.resolveRemote(settings, app)
        if (!providerSource.useRemoteRoute(remote)) {
            postText("Configure a chave de IA na tela Modelo IA para gerar esta parte.")
            return
        }
        val generator = OutlineGeneratorImpl(providerSource.createFor(remote, app))
        val request = buildStructureFromPastedRequest(
            section, sourceText, materialNature = materialNature,
        )
        val proposal = try {
            generator.generate(request)
        } catch (_: Exception) {
            null
        }
        if (proposal == null) {
            postText("Não consegui estruturar o texto. Tente novamente.")
            return
        }
        val validation = OutlineProposalValidator.validate(proposal)
        if (validation is com.bettertalker.app.domain.planning.ValidationResult.Invalid) {
            postText(
                "A estrutura veio inválida (${validation.errors.joinToString(", ")}). " +
                    "Tente novamente."
            )
            return
        }
        val sectionsNow = db.speechSectionDao().forNote(nid).map { it.toDomain() }
        _noteStructureProposal.value = NoteStructureProposalUi(
            id = newId("nsp"),
            noteId = nid,
            title = proposal.title,
            summary = proposal.summary,
            totalMinutes = proposal.totalMinutes,
            sections = proposal.sections,
            hints = signal.hints,
            currentSectionCount = sectionsNow.size,
            noteBaseHash = noteStructureHash(db.noteDao().get(nid)?.title, sectionsNow),
        )
        post(
            false,
            "text",
            ChatCodec.escMap(mapOf("text" to "— Estrutura proposta a partir do texto colado —")),
        )
    }

    /**
     * F5b (Modo C): aceita a proposta de nota — revalida, barra stale (hash
     * da nota inteira) e SUBSTITUI as seções via `OutlineImportService.persist`
     * (atômico). `approvedAt` não é tocado: aprovação é passo separado.
     */
    fun acceptNoteStructureProposal() {
        val ui = _noteStructureProposal.value ?: return
        if (ui.applied) return
        viewModelScope.launch {
            when (val d = decideNoteStructureAccept(ui, currentNoteStructureHash())) {
                NoteStructureAcceptDecision.Invalid ->
                    _noteStructureProposal.value = ui.copy(notice = NOTE_STRUCTURE_INVALID_NOTICE)
                NoteStructureAcceptDecision.Stale ->
                    _noteStructureProposal.value = ui.copy(notice = NOTE_STRUCTURE_STALE_NOTICE)
                is NoteStructureAcceptDecision.Apply -> {
                    try {
                        // F5c: contagem REAL (intro + bodies + conclusão).
                        val total = outlineImportService.persist(
                            d.conversion,
                            DiscourseType.S34_DISCOURSE,
                        )
                        _noteStructureProposal.value = ui.copy(
                            applied = true,
                            notice = structureAppliedNotice(total),
                        )
                    } catch (_: Exception) {
                        _noteStructureProposal.value = ui.copy(notice = NOTE_STRUCTURE_FAILED_NOTICE)
                    }
                }
            }
        }
    }

    /** F5b: rejeita a proposta de nota — só marca a UI, nada é escrito. */
    fun rejectNoteStructureProposal() {
        val ui = _noteStructureProposal.value ?: return
        _noteStructureProposal.value = ui.copy(notice = NOTE_STRUCTURE_REJECTED_NOTICE)
    }

    /** F5b: hash atual da nota (título + seções), para o gate de stale. */
    private suspend fun currentNoteStructureHash(): String {
        val nid = noteId ?: return ""
        val sections = db.speechSectionDao().forNote(nid).map { it.toDomain() }
        return noteStructureHash(db.noteDao().get(nid)?.title, sections)
    }

    // ---------- F5d (Modo B): ângulos para um discurso do zero ----------

    /**
     * F5d (Modo B): propõe até 3 ângulos para [theme] via `OutlineProposer`
     * (retrieval + 1 geração por ângulo; cada uma já validada na origem).
     * A escolha cria uma `NoteStructureProposalUi` — mesmo cartão e aceite
     * do #5b, sem lógica duplicada.
     */
    private suspend fun proposeAnglesFor(theme: String?) {
        detachStructuredProgress()
        val clean = theme?.trim()?.takeIf { it.isNotBlank() }
        if (clean == null) {
            postText(ANGLES_NEEDS_THEME_MESSAGE)
            return
        }
        val remote = providerSource.resolveRemote(settings, app)
        if (!providerSource.useRemoteRoute(remote)) {
            postText("Configure a chave de IA na tela Modelo IA para gerar esta parte.")
            return
        }
        val proposals = try {
            OutlineProposerFactory(
                passageDao = db.passageDao(),
                attachmentDao = db.attachmentDao(),
                llmProvider = providerSource.createFor(remote, app),
            ).create().propose(clean, ANGLES_TOTAL_MINUTES, Audience.GENERAL)
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            emptyList()
        }
        when (val outcome = buildAnglesOutcome(clean, proposals)) {
            is AnglesOutcome.Error -> postText(outcome.message)
            is AnglesOutcome.Ui -> {
                _multiProposal.value = outcome.ui
                post(
                    false,
                    "text",
                    ChatCodec.escMap(mapOf(
                        "text" to "— ${outcome.ui.proposals.size} ângulos propostos para: " +
                            "${outcome.ui.theme} —",
                    )),
                )
            }
        }
    }

    /**
     * #8f: Necessidades Locais — discurso curto do zero, sem esboço. Reusa o
     * mesmo gerador/validador do #5b (regra de refs relaxada) e o mesmo
     * cartão de aceite (NoteStructureProposalUi). Refs do acervo entram
     * quando há Bíblia indexada; nunca bloqueiam.
     */
    private suspend fun generateLocalNeeds(
        inputs: com.bettertalker.app.data.copilot.ChatRouter.LocalNeedsInputs,
    ) {
        detachStructuredProgress()
        val nid = noteId
        if (nid == null) {
            postText("Abra uma nota para eu montar o discurso.")
            return
        }
        val remote = providerSource.resolveRemote(settings, app)
        if (!providerSource.useRemoteRoute(remote)) {
            postText("Configure a chave de IA na tela Modelo IA para gerar esta parte.")
            return
        }
        // B3: refs do acervo quando houver Bíblia indexada (vazio = segue sem).
        val bibleRefs = try {
            com.bettertalker.app.data.planning.RoomBibleIndex(
                com.bettertalker.app.data.repo.RoomRetrievalRepository(
                    db.passageDao(), db.attachmentDao()
                ),
                db.attachmentDao(),
            ).findByTheme(inputs.theme, 3)
        } catch (_: Exception) {
            emptyList()
        }
        val generator = com.bettertalker.app.data.planning.OutlineGeneratorImpl(
            providerSource.createFor(remote, app),
        )
        val request = com.bettertalker.app.domain.planning.OutlineGenerationRequest(
            id = newId("nl"),
            theme = inputs.theme,
            totalMinutes = inputs.minutes,
            audience = inputs.audience,
            angle = com.bettertalker.app.domain.planning.OutlineAngle.PRACTICAL,
            bibleRefs = bibleRefs,
            publicationRefs = emptyList(),
            methodPrinciples = emptyList(),
        )
        val proposal = try {
            generator.generate(request)
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            null
        }
        if (proposal == null) {
            postText("Não consegui gerar o discurso. Tente novamente.")
            return
        }
        val validation = com.bettertalker.app.domain.planning.OutlineProposalValidator
            .validate(proposal, allowEmptyRefs = true)
        if (validation is com.bettertalker.app.domain.planning.ValidationResult.Invalid) {
            postText(
                "A estrutura veio inválida (${validation.errors.joinToString(", ")}). Tente novamente."
            )
            return
        }
        val sectionsNow = db.speechSectionDao().forNote(nid).map { it.toDomain() }
        _noteStructureProposal.value = NoteStructureProposalUi(
            id = newId("nsp"),
            noteId = nid,
            title = proposal.title,
            summary = proposal.summary,
            totalMinutes = proposal.totalMinutes,
            sections = proposal.sections,
            hints = emptyList(),
            currentSectionCount = sectionsNow.size,
            noteBaseHash = noteStructureHash(db.noteDao().get(nid)?.title, sectionsNow),
            allowEmptyRefs = true,
        )
        post(
            false,
            "text",
            ChatCodec.escMap(mapOf(
                "text" to "— Estrutura proposta para Necessidades Locais: ${inputs.theme} —",
            )),
        )
    }

    /**
     * #20-fix-a / v4.2: gera a Tribuna da nota — uma chamada por seção,
     * salvando cada cápsula logo após a resposta. Não streama; não passa pelo
     * gate (o texto é para o usuário editar).
     */
    fun generateTribuna(onResult: (TribunaResult) -> Unit = {}) {
        viewModelScope.launch {
            val nid = noteId
            if (nid == null) {
                onResult(TribunaFailures.noNote())
                return@launch
            }
            val remote = providerSource.resolveRemote(settings, app)
            if (!providerSource.useRemoteRoute(remote)) {
                val failure = TribunaFailures.noAiKey()
                postText(failure.message)
                onResult(failure)
                return@launch
            }
            val usable = db.speechSectionDao().forNote(nid)
                .map { it.toDomain() }
                .filter { it.contentHtml.isNotBlank() }
            if (usable.isEmpty()) {
                val failure = TribunaFailures.emptySections()
                postText(failure.message)
                onResult(failure)
                return@launch
            }
            val provider = providerSource.createFor(
                remote, app, thinkingEffortFor(_thinkingMode.value)
            )
            val noteDetail = settings.tribunaDetail(nid).first()
            var saved = 0
            var failed = 0
            usable.forEachIndexed { index, section ->
                val detail = settings.tribunaSectionDetail(nid, section.id).first()
                    ?: noteDetail
                val capsule = generateTribunaCapsule(
                    provider = provider,
                    section = section,
                    nextSectionTitle = usable.getOrNull(index + 1)?.title,
                    detail = detail,
                )
                if (capsule == null) {
                    failed++
                } else {
                    db.speechSectionDao().upsert(
                        section.copy(
                            tribunaJson = capsule.toJson(),
                            updatedAt = System.currentTimeMillis(),
                        ).toEntity()
                    )
                    saved++
                }
            }
            if (saved == 0) {
                val failure = TribunaFailures.emptyResponse()
                postText(failure.message)
                onResult(failure)
            } else {
                val extra = if (failed > 0) " ($failed sem resposta)" else ""
                post(
                    false,
                    "text",
                    ChatCodec.escMap(mapOf(
                        "text" to "— Mapa mental gerado para $saved seções$extra —",
                    )),
                )
                onResult(TribunaResult.Success)
            }
        }
    }

    /**
     * v4.2: regenera SÓ uma seção da Tribuna (a partir da tela da Tribuna).
     * Mesmo contrato de provider/orçamento da geração completa.
     */
    fun regenerateTribunaSection(
        sectionId: String,
        onResult: (TribunaResult) -> Unit = {},
    ) {
        viewModelScope.launch {
            val remote = providerSource.resolveRemote(settings, app)
            if (!providerSource.useRemoteRoute(remote)) {
                val failure = TribunaFailures.noAiKey()
                postText(failure.message)
                onResult(failure)
                return@launch
            }
            val entity = db.speechSectionDao().get(sectionId)
            if (entity == null) {
                onResult(TribunaFailures.noNote())
                return@launch
            }
            val section = entity.toDomain()
            if (section.contentHtml.isBlank()) {
                val failure = TribunaFailures.emptySections()
                postText(failure.message)
                onResult(failure)
                return@launch
            }
            val nextTitle = db.speechSectionDao().forNote(section.noteId)
                .map { it.toDomain() }
                .sortedBy { it.order }
                .firstOrNull { it.order > section.order }
                ?.title
            val provider = providerSource.createFor(
                remote, app, thinkingEffortFor(_thinkingMode.value)
            )
            val detail = settings.tribunaSectionDetail(section.noteId, section.id).first()
                ?: settings.tribunaDetail(section.noteId).first()
            val capsule = generateTribunaCapsule(provider, section, nextTitle, detail)
            if (capsule == null) {
                val failure = TribunaFailures.providerFailed()
                onResult(failure)
            } else {
                db.speechSectionDao().upsert(
                    section.copy(
                        tribunaJson = capsule.toJson(),
                        updatedAt = System.currentTimeMillis(),
                    ).toEntity()
                )
                onResult(TribunaResult.Success)
            }
        }
    }

    /**
     * v4.2/v5.1: uma seção = 1 chamada; o orçamento e as regras variam com o
     * nível de detalhe. Recebe só legendas das imagens (texto); o provider é
     * DeepSeek texto-only.
     */
    private suspend fun generateTribunaCapsule(
        provider: com.bettertalker.app.data.llm.LlmProvider,
        section: com.bettertalker.app.domain.speech.SpeechSection,
        nextSectionTitle: String?,
        detail: com.bettertalker.app.domain.speech.TribunaDetail =
            com.bettertalker.app.domain.speech.TribunaDetail.STANDARD,
    ): com.bettertalker.app.domain.speech.TribunaCapsule? {
        val images = runCatching { db.noteImageDao().forSection(section.id) }
            .getOrDefault(emptyList())
        val subPoints = runCatching {
            db.subPointDao().forSection(section.id).map { it.outlineText }
        }.getOrDefault(emptyList())
        val prompt = com.bettertalker.app.data.copilot.buildTribunaSectionPrompt(
            section = section,
            images = images.map {
                com.bettertalker.app.data.copilot.TribunaImageHint(
                    id = it.id,
                    caption = it.caption,
                    kind = it.kind,
                )
            },
            nextSectionTitle = nextSectionTitle,
            subPoints = subPoints,
            detail = detail,
        )
        val res = try {
            kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                provider.generate(
                    com.bettertalker.app.data.llm.LlmRequest(
                        text = prompt,
                        action = com.bettertalker.app.data.llm.LlmAction.CHAT,
                        message = prompt,
                        maxOutputTokens = OutputBudget.tribunaSection(
                            section.minutes, images.size, detail,
                        ),
                        maxOutputTokensCap = OutputBudget.TRIBUNA_DETAILED_MAX,
                    )
                )
            }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            null
        } ?: return null
        android.util.Log.i(
            "CopilotLLM",
            generationTelemetry(
                route = "tribuna-section",
                text = res.text,
                budget = res.meta.budget,
                finishReason = res.meta.finishReason,
                truncated = res.meta.finishReason == "length",
                thinking = res.meta.thinking,
                attempts = res.meta.attempts,
                retries = res.meta.retries,
            ).line(),
        )
        if (res.meta.finishReason == "length") return null
        val json = com.bettertalker.app.data.edit.extractJsonFence(res.text) ?: res.text
        return com.bettertalker.app.domain.speech.tribunaCapsuleFromJson(json)
            ?.copy(
                sectionId = section.id,
                cueSheetVersion = 2,
            )
    }

    /**
     * F5d: escolhe 1 ângulo — marca o card como resolvido e cria a
     * `NoteStructureProposalUi` correspondente (reuso integral do #5b:
     * stale + persist + contagem real). Revalida antes (defensivo).
     */
    fun chooseMultiProposal(proposalId: String) {
        val ui = _multiProposal.value ?: return
        if (ui.chosen != null) return
        val proposal = ui.proposals.firstOrNull { it.id == proposalId } ?: return
        if (OutlineProposalValidator.validate(proposal) is
            com.bettertalker.app.domain.planning.ValidationResult.Invalid
        ) {
            _multiProposal.value = ui.copy(notice = MULTI_PROPOSAL_INVALID_NOTICE)
            return
        }
        val nid = noteId
        if (nid == null) {
            _multiProposal.value = ui.copy(notice = MULTI_PROPOSAL_NEEDS_NOTE_NOTICE)
            return
        }
        _multiProposal.value = ui.copy(chosen = proposal.id)
        viewModelScope.launch {
            val sectionsNow = db.speechSectionDao().forNote(nid).map { it.toDomain() }
            _noteStructureProposal.value = noteStructureProposalFromChoice(
                ui = ui.copy(chosen = proposal.id),
                proposalId = proposalId,
                noteId = nid,
                currentSectionCount = sectionsNow.size,
                noteBaseHash = noteStructureHash(db.noteDao().get(nid)?.title, sectionsNow),
            ) ?: return@launch
        }
    }

    fun dismissProposalNotice() {
        _proposal.value = _proposal.value?.copy(notice = null)
    }

    /**
     * “Sim/Não” do CARD: a âncora é `cardGateMessageId` e o card precisa ser
     * a última fala do Copilot. “Sim” faz append; “Não” dispensa. Qualquer
     * outro texto (ou card que não é a última fala) segue o fluxo normal.
     */
    private suspend fun resolveCardShortAnswer(text: String): Boolean {
        // 1C.2.0: só resposta curta e inequívoca aplica card. "Fechado, use
        // esta introdução…" ou "sim, mas…" são conversa, não aceite.
        if (!isShortProposalAnswer(text)) return false
        val nid = noteId ?: return false
        val lastCopilot = db.chatDao().all(nid)
            .filter { it.isActive }
            .lastOrNull { !it.fromMe }
            ?: return false
        val map = ChatCodec.unescMap(lastCopilot.payload)
        val card = CardPayload.fromMap(map) ?: return false
        if (card.gateMessageId != lastCopilot.id) {
            CardMetrics.gate("IGNORED", "not_last")
            return false
        }
        var exists = false
        var hash: String? = null
        when (card.targetKind) {
            CardTargetKind.SECTION -> {
                val section = card.targetId?.let { db.speechSectionDao().get(it) }
                exists = section != null
                hash = section?.let { hashText(it.contentHtml) }
            }
            CardTargetKind.NOTE -> {
                val note = card.targetId?.let { db.noteDao().get(it) }
                exists = note != null
                hash = note?.let { hashText(it.richHtml) }
            }
            null -> Unit
        }
        val status = resolveCardStatus(card, targetExists = exists, currentTargetHash = hash)
        if (!canGateCard(
                status = status,
                isLastCopilotMessage = true,
                applied = card.status == CardStatus.APPLIED,
            )
        ) {
            val reason = when {
                card.status == CardStatus.APPLIED -> "applied"
                status == CardStatus.SUPERSEDED -> "superseded"
                status == CardStatus.NO_TARGET -> "no_target"
                status == CardStatus.TARGET_MISSING -> "target_missing"
                status == CardStatus.DISMISSED || status == CardStatus.FAILED -> "status"
                else -> "not_gateable"
            }
            CardMetrics.gate("IGNORED", reason)
            return false
        }
        return when {
            proposalAnswerIsYes(text) -> {
                CardMetrics.gate("ACCEPT")
                applyCard(lastCopilot.id, CardInsertMode.APPEND, gate = true)
                true
            }
            proposalAnswerIsNo(text) -> {
                CardMetrics.gate("REJECT")
                dismissCardNow(lastCopilot.id, reason = "GATE_NO")
                logCard(lastCopilot.id, "GATE_NO", card, 0, gate = true)
                true
            }
            else -> false
        }
    }

    /**
     * “Sim/Não” do cartão de proposta: ação pendente, executada antes do
     * router/LLM. Só dispara quando a última fala do Copilot é o summary
     * desta proposta; texto extra ou outra seção não aplicam.
     */
    private suspend fun resolveProposalShortAnswer(text: String): Boolean {
        val pending = _proposal.value ?: return false
        val nid = noteId ?: return false
        val lastCopilot = db.chatDao().all(nid)
            .lastOrNull { !it.fromMe && it.isActive }
        val action = proposalGateAction(
            text = text,
            hasPendingProposal = true,
            applied = pending.applied,
            proposalMessageId = pending.proposalMessageId,
            lastCopilotMessageId = lastCopilot?.id,
            proposalSectionId = pending.sectionId,
            currentScopeId = _chatScope.value,
        )
        return when (action) {
            ProposalGateAction.NONE -> false
            ProposalGateAction.OTHER_SCOPE -> {
                val title = pending.sectionId
                    ?.let { db.speechSectionDao().get(it)?.title }
                    ?.takeIf { it.isNotBlank() }
                    ?: "outra seção"
                // Aviso no próprio card (não cria mensagem nova): a última
                // fala do Copilot continua sendo o summary, então o usuário
                // pode voltar ao tópico certo e responder "Sim".
                _proposal.value = pending.copy(
                    notice = "A proposta é da seção “$title”. Abra esse tópico para aplicar.",
                )
                true
            }
            ProposalGateAction.ACCEPT -> {
                // acceptProposalNow seta o notice quando stale/inválida; o
                // próprio card mostra o motivo, sem nova mensagem quebrar o gate.
                // O aviso de "outra seção" é descartado no aceite; notices de
                // fidelidade da geração são preservados.
                val toApply = if (pending.notice?.startsWith("A proposta é da seção") == true) {
                    pending.copy(notice = null)
                } else {
                    pending
                }
                acceptProposalNow(toApply, forceReplace = false)
                true
            }
            ProposalGateAction.REJECT -> {
                rejectProposalNow(pending)
                true
            }
        }
    }

    /**
     * Responde "sim"/"não" à confirmação pendente. Retorna true se consumiu.
     * Qualquer outra coisa devolve false (o fluxo normal invalida o pendente).
     */
    private suspend fun resolveConfirm(text: String): Boolean {
        val action = pendingConfirm ?: return false
        return when {
            proposalAnswerIsYes(text) -> {
                pendingConfirm = null
                action()
                true
            }
            proposalAnswerIsNo(text) -> {
                pendingConfirm = null
                postText("Tudo bem — o esboço continua como está.")
                true
            }
            else -> false
        }
    }

    /**
     * T3 (Mini Discurso) — "insira isso no mini discurso", "coloque no
     * discurso" etc. Insere a última resposta de TEXTO do Copilot no tópico
     * em foco (mesmo pipeline do botão "Inserir no tópico") e confirma.
     * Determinístico: nunca vai ao LLM. Retorna true se consumiu a mensagem.
     */
    private suspend fun resolveInsertCommand(text: String): Boolean {
        // #10c: escrita ancora em seção — em Discurso inteiro, orienta trocar
        // (cobre recortes e o fluxo anafórico).
        val writeIntent = parseInsertSnippet(text) != null ||
            com.bettertalker.app.data.copilot.ChatRouter.isInsertIntoSpeechCommand(text)
        focusBlockedNotice(_focusMode.value, insert = writeIntent, nav = false)?.let {
            postText(it)
            return true
        }
        // #8c (GAP-2): recorte por comando — "insira a opção 2", "insira a 3",
        // "insira o parágrafo 1", "insira de X a Y", "insira só isso".
        val snippet = parseInsertSnippet(text)
        if (snippet != null) {
            val last = lastCopilotText()
            if (last.cancelled) {
                postText("A última resposta foi cancelada; gere o texto novamente.")
                return true
            }
            if (last.text.isBlank()) {
                postText("Não há uma resposta minha recente para inserir. Gere o texto e tente de novo.")
                return true
            }
            val cut = extractSnippet(last.text, snippet)
            if (cut.isNullOrBlank()) {
                postText("Não encontrei ${snippetLabel(snippet)} na última resposta.")
                return true
            }
            insertEligibleSnippetIntoScope(last.messageId, cut)
            postText(insertConfirmation(currentTopicName()) + " ✔")
            return true
        }
        if (!com.bettertalker.app.data.copilot.ChatRouter.isInsertIntoSpeechCommand(text)) {
            return false
        }
        val last = lastCopilotText()
        if (last.cancelled) {
            postText("A última resposta foi cancelada; gere o texto novamente.")
            return true
        }
        if (last.text.isBlank()) {
            postText("Não há uma resposta minha recente para inserir. Gere o texto e tente de novo.")
            return true
        }
        insertEligibleTextIntoScope(last.messageId, last.text)
        val topic = currentTopicName()
        postText(insertConfirmation(topic) + " ✔")
        return true
    }

    private data class LastCopilot(
        val messageId: String = "",
        val text: String = "",
        val cancelled: Boolean = false,
    )

    /** Última resposta de texto do Copilot; cancelada nunca é candidata. */
    private suspend fun lastCopilotText(): LastCopilot {
        val nid = noteId ?: return LastCopilot()
        val entity = db.chatDao().all(nid)
            .asReversed()
            .firstOrNull { !it.fromMe && it.kind == "text" }
            ?: return LastCopilot()
        val payload = ChatCodec.unescMap(entity.payload)
        if (payload.isCancelledTurn()) return LastCopilot(entity.id, "", true)
        return LastCopilot(
            messageId = entity.id,
            text = eligibleTextForUse(entity.id, payload["text"].orEmpty()).trim(),
        )
    }

    /** Título do tópico em foco (null = conversa sem alvo). */
    private suspend fun currentTopicName(): String? {
        val sid = _pushedContext?.sectionId ?: return null
        return db.speechSectionDao().get(sid)?.title?.takeIf { it.isNotBlank() }
    }

    /**
     * Comandos sobre a prévia do esboço ("vincular", "tópico 2 chama X",
     * "10 min no 3", "remover o 2", "fundir 1 e 2", "descartar").
     * Retorna true se consumiu a mensagem.
     */
    private suspend fun resolveDraftCommand(text: String): Boolean {
        val t = com.bettertalker.app.data.util.normalizeText(text)
        fun has(vararg ws: String) = ws.any { w -> t.contains(w) }
        val draftActive = _draft.value.isNotEmpty()

        if (has("vincul")) {
            if (!draftActive) {
                postText("Nada para vincular — toque no + para importar ou colar o esboço.")
                return true
            }
            pendingAsk = null
            linkDraft()
            return true
        }
        if ((has("cancel", "descart") && (has("esboc", "rascunho", "previa") || draftActive)) ||
            ((t == "cancelar" || t == "cancela" || t == "descarta") && draftActive)
        ) {
            if (!draftActive) return false
            pendingAsk = null
            clearDraft()
            postText("Prévia descartada.")
            return true
        }
        if (!draftActive) return false

        val nums = Regex("""\b([1-9]|10)\b""").findAll(t)
            .map { it.groupValues[1].toInt() - 1 }.toList()
        // fundir/juntar/mesclar 1 e 2
        if (has("fund", "junt", "mescl", "unir", "combin")) {
            if (nums.size >= 2) {
                val cur = _draft.value
                if (nums[0] in cur.indices && nums[1] in cur.indices && nums[0] != nums[1]) {
                    acceptMerge(nums[0], nums[1])
                    postText("Tópicos fundidos ✓")
                } else {
                    postText("Diga dois números válidos (1 a ${cur.size}).")
                }
            } else {
                postText("Quais tópicos? Ex: “fundir 1 e 2”.")
            }
            return true
        }
        // remover/excluir/apagar/tirar o tópico N (sem "esboço" -> não é unlink)
        if (has("remov", "exclu", "apag") && !has("esboc")) {
            val i = nums.firstOrNull()
            if (i != null && i in _draft.value.indices) {
                removeDraft(i)
            } else {
                postText("Qual tópico? Ex: “remover o 2”.")
            }
            return true
        }
        // incluir/marcar/pular/ignorar o N
        if (has("inclu", "marc", "pul", "ignor", "tir")) {
            val i = nums.firstOrNull()
            if (i != null && i in _draft.value.indices) {
                val want = has("inclu", "marc")
                val cur = _draft.value[i].included
                if (cur != want) toggleDraftInclude(i)
            } else {
                postText("Qual tópico? Ex: “incluir o 4”.")
            }
            return true
        }
        // minutos: "10 min no 3", "tópico 3 tem 5 minutos"
        if (has("min")) {
            val minMatch = Regex("""\b(\d{1,3})\s*min""").find(t)
            val mins = minMatch?.groupValues?.get(1)?.toIntOrNull()
            // o número dos minutos não é índice: remove antes de procurar o tópico
            val rest = minMatch?.let { t.removeRange(it.range) } ?: t
            val i = Regex("""\b([1-9]|10)\b""").findAll(rest)
                .map { it.groupValues[1].toInt() - 1 }.firstOrNull()
            if (mins != null && i != null && i in _draft.value.indices) {
                updateDraftMinutes(i, mins)
            } else {
                postText("Ex: “10 min no 3”.")
            }
            return true
        }
        // renomear: "tópico 2 chama X", "renomear 2 para X", "2 passa a se chamar X"
        if (has("chama", "renome", "titulo", "nome", "chamar")) {
            val i = nums.firstOrNull()
            val name = Regex(
                """(?i)(?:chama(?:-se)?|renome\w*|t[íi]tulo|nome|chamar)\s+(?:de\s+|para\s+|como\s+)?(.+)"""
            ).find(text)?.groupValues?.get(1)?.trim()?.trimEnd('.', '!', '?').orEmpty()
            if (i != null && i in _draft.value.indices && name.isNotBlank()) {
                updateDraftTitle(i, name)
            } else {
                postText("Ex: “tópico 2 chama Conclusão”.")
            }
            return true
        }
        return false
    }

    /**
     * Resolve respostas curtas à pergunta pendente ("a 2", "conclusão", "3").
     * Retorna true se consumiu a mensagem.
     */
    private suspend fun resolveFollowUp(text: String): Boolean {        return when (val pend = pendingAsk) {
            is PendingAsk.Sections -> {
                val num = ChatIntent.parseNumber(text)
                val target = num?.let { pend.options.getOrNull(it) }
                    ?: ChatIntent.matchSection(text, outlineSections.value.map {
                        ChatIntent.SectionRef(it.title, it.body)
                    })
                if (target != null) {
                    pendingAsk = null
                    answerIdeas(target, text)
                    true
                } else if (num != null) {
                    post(false, "text", ChatCodec.escMap(mapOf(
                        "text" to "Só tenho ${pend.options.size} seções (1 a ${pend.options.size}). Qual delas?")))
                    true
                } else {
                    false
                }
            }
            is PendingAsk.Insert -> {
                val num = ChatIntent.parseNumber(text)
                if (num != null) {
                    if (num in 0 until pend.count) {
                        pendingAsk = null
                        answerInsert(num)
                    } else {
                        post(false, "text", ChatCodec.escMap(mapOf(
                            "text" to "Só tenho ${pend.count} ideias (1 a ${pend.count}). Qual delas?")))
                    }
                    true
                } else {
                    false
                }
            }
            null -> false
        }
    }

    /**
     * "mais", "outra", "fala mais (sobre X)": regenera ideias da última seção
     * ou aprofunda o último tópico. Retorna true se consumiu.
     */
    private suspend fun resolveMore(text: String): Boolean {
        if (!ChatIntent.isFollowUpMore(text)) return false
        val n = com.bettertalker.app.data.util.normalizeText(text)
        val continuationFirst =
            Regex("""^(outr[oa]s?|mais)\b""").containsMatchIn(n)
        // pedido explícito ("exemplo para X") não é continuação -> classifica
        if (!continuationFirst && ChatIntent.exampleKindHint(text) != null) return false
        // "desenvolva ..." explícito também classifica (não é continuação)
        if (!continuationFirst && ChatIntent.hasDevelopVerbs(text)) return false
        val extra = ChatIntent.stripMoreWords(text)
            .replace(Regex("""\b(sobre|de|do|da|em|para|pra)\b"""), " ")
            .replace(Regex("""\s+"""), " ").trim()
        if (extra.isNotEmpty()) {
            val topic = listOfNotNull(lastTopic, extra).joinToString(" ").trim()
            answerAsk(topic)
            return true
        }
        val sec = lastSection
        if (sec != null && outlineSections.value.any { it.title == sec }) {
            // "outro exemplo" regenera exemplo; "desenvolva mais" desenvolve;
            // "mais" após rascunho continua o rascunho; senão, ideias
            val hasExample = n.contains("exemplo")
            val hasDevelop = ChatIntent.hasDevelopVerbs(text)
            when {
                hasExample -> answerExample(lastExampleKind, sec, text)
                hasDevelop || lastWasDevelop -> answerDevelop(sec, text)
                lastExampleKind != null -> answerExample(lastExampleKind, sec, text)
                else -> answerIdeas(sec, text)
            }
        } else {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Sobre o quê? Diga o tema ou a seção.")))
        }
        return true
    }

    private fun helpText(): String =
        "Posso: responder sobre um tema (com citações dos seus materiais), " +
            "gerar ideias por seção, resumir, verificar referências da nota e do esboço, " +
            "mostrar as seções, desvincular o esboço, " +
            "mostrar as bases e inserir sugestões na nota. " +
            "Respondo continues: “a 2”, “mais”, “fala mais sobre fé”. " +
            "Com prévia ativa: “vincular”, “tópico 2 chama X”, “10 min no 3”, " +
            "“remover o 2”, “fundir 1 e 2”, “sincronizar esboço”, “desenvolva a introdução”. Exemplos:\n" +
            "• “ideias para a conclusão”\n• “exemplo para a conclusão”\n• “como introduzir?”\n• “o que dizem sobre fé?”\n• “o que diz Gênesis 1:26?”\n• “insere a segunda”\n• “quais refs faltam?”\n• “refs do esboço”\n• “mostre as seções”"

    private suspend fun answerAsk(
        topic: String,
        finalResponse: Boolean = false,
        simplify: Boolean = false,
    ) {
        // P36 — explicação com provider indisponível: mensagem coerente com
        // a causa real. Antes, este caminho exigia esboço mesmo quando ele já
        // estava vinculado. Leitura literal é determinística e passa direto.
        if (!isDirectBibleRead(topic) && isProviderExplanationRequest(topic)) {
            val currentRemote = providerSource.resolveRemote(settings, app)
            if (!providerSource.useRemoteRoute(currentRemote)) {
                post(
                    false, "text",
                    ChatCodec.escMap(mapOf("text" to providerUnavailableExplanationMessage())),
                    MessageOrigin.LOCAL,
                    finalResponse = finalResponse,
                )
                return
            }
        }
        // P21/P36 — leitura direta e explicações não dependem de esboço.
        // Perguntas que realmente dependem do material da nota mantêm o gate.
        val needsOutlineForAsk = askRequiresOutline(topic) && requiresOutlineForAsk(topic)
        if (needsOutlineForAsk && needOutline()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Para responder com base nos materiais, toque no + e vincule um esboço.")),
                MessageOrigin.LOCAL, finalResponse = finalResponse)
            return
        }
        lastTopic = topic
        val scope = refScope()
        // J05 — recuperação bíblica explícita ANTES dos retornos antecipados.
        // `biblePassages` exige TNM indexada e ref exata; sem isso, devolve
        // vazio e a falha continua honesta. Nenhuma interpretação é gerada.
        val directRead = isDirectBibleRead(topic)
        // J05 — recuperação bíblica explícita ANTES dos retornos temáticos.
        val textsByReference = RefDetector.detectBible(topic).take(2).associate { b ->
            val reference = "${b.label} ${b.chapter}:${b.verse}"
            reference to repo.biblePassages(reference, 2).map { it.passage.text }
        }
        val bibleLines = retrieveBibleForAsk(topic, textsByReference)
        val bibleBlock = retrievedBibleBlock(bibleLines)
        val readSatisfied = directRead && bibleBlock.isNotBlank()
        android.util.Log.i(
            "BibleReadLocal",
            "resolve refs=${bibleLines.size} direct=$directRead satisfied=$readSatisfied",
        )
        val hits = repo.askScoped(topic, noteId, 6,
            extraIds = scope.keys.toList(), extraLabels = scope)
        val plan = if (hits.isEmpty()) {
            val missing = missingMatterText()
            val detail = (if (missing.isNotBlank()) "\n\n$missing" else "") + staleBodiesHint()
            planAskAnswer(
                topic = topic, directRead = directRead, bibleBlock = bibleBlock,
                thematicHitCount = 0, contentHitCount = 0, missingDetail = detail,
                contentLines = emptyList(),
                missingBases = if (readSatisfied) emptyList() else repo.missingBases(),
                simplify = simplify,
            )
        } else {
            // SÓ conteúdo (citadas): be/th instruem a estrutura, nunca são matéria
            val content = com.bettertalker.app.data.repo.contentHits(hits)
            if (content.isEmpty()) {
                planAskAnswer(
                    topic = topic, directRead = directRead, bibleBlock = bibleBlock,
                    thematicHitCount = hits.size, contentHitCount = 0, missingDetail = "",
                    contentLines = emptyList(),
                    missingBases = if (readSatisfied) emptyList() else repo.missingBases(),
                    simplify = simplify,
                )
            } else {
                val lines = content.mapNotNull { h ->
                    val trecho = h.passage.text.take(180)
                    ChatBiblicalSupport.retrievedExcerpt(h.source, trecho)
                }
                planAskAnswer(
                    topic = topic, directRead = directRead, bibleBlock = bibleBlock,
                    thematicHitCount = hits.size, contentHitCount = content.size,
                    missingDetail = "", contentLines = lines,
                    missingBases = emptyList(), simplify = simplify,
                )
            }
        }
        post(false, "text", ChatCodec.escMap(mapOf("text" to plan.body)),
            MessageOrigin.LOCAL, finalResponse = finalResponse)
        if (plan.postBases) {
            post(false, "bases", ChatCodec.escMap(mapOf(
                "text" to "Faltam estas bases:",
                "slots" to plan.bases.joinToString(","))),
                MessageOrigin.LOCAL)
        }
    }

    /**
     * Refs do corpo da seção na conversa: trechos exatos das capituladas
     * ("Da referência") + mensagem com todas p/ baixar e citar.
     * No máximo 1 bloco exato + 1 mensagem de refs por resposta.
     */
    private suspend fun postSectionRefs(target: OutlineSection) {
        val refs = RefDetector.detect(target.title + "\n" + target.body)
        if (refs.isEmpty()) return
        for (ref in refs) {
            if (RefDetector.chapterOf(ref.raw) == null) continue
            val passages = repo.refPassages(ref, 2)
            if (passages.isEmpty()) continue
            val p = passages.first()
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Da referência (${ref.label}):\n“${p.passage.text.take(220)}” [${p.source}]")),
                MessageOrigin.LOCAL)
            break
        }
        val statuses = repo.checkRefsList(refs)
        if (statuses.isNotEmpty()) {
            post(false, "refs", ChatCodec.escMap(mapOf(
                "title" to "Referências de “${target.title}”",
                "text" to "Referências de “${target.title}”",
                "detected" to RefDetector.detectedToJson(statuses.map { it.ref }))),
                MessageOrigin.LOCAL)
        }
    }

    private suspend fun answerIdeas(sectionHint: String?, raw: String) {
        if (needOutline()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Vincule um esboço primeiro — assim gero ideias por seção, na ordem do raciocínio.")),
                MessageOrigin.LOCAL)
            return
        }
        val secs = outlineSections.value
        val exact = sectionHint?.let { h -> secs.firstOrNull { it.title == h } }
        val target = exact ?: when {
            sectionHint != null -> null // citou uma seção que não existe
            secs.size == 1 -> secs.first()
            else -> null // várias seções: precisa escolher
        }
        if (target == null) {
            if (sectionHint == null && secs.size > 1) {
                val opts = secs.mapIndexed { i, s -> "${i + 1}. ${s.title}" }.joinToString("\n")
                pendingAsk = PendingAsk.Sections(secs.map { it.title })
                post(false, "text", ChatCodec.escMap(mapOf(
                    "text" to "Para qual seção? Diga o número ou o nome:\n$opts")),
                    MessageOrigin.LOCAL)
            } else {
                post(false, "text", ChatCodec.escMap(mapOf(
                    "text" to "Não achei a seção. Diga o nome dela como está no esboço.")),
                    MessageOrigin.LOCAL)
            }
            return
        }
        val idx = secs.indexOf(target)
        val neighbors = listOfNotNull(
            secs.getOrNull(idx - 1)?.title, secs.getOrNull(idx + 1)?.title)
        val scope = refScope()
        postSectionRefs(target)
        val cards = repo.ideasForSection(target, neighbors, sectionHint ?: raw, noteId,
            scope.keys.toList(), scope, childTitles(secs, idx))
        if (cards.isEmpty()) {
            val missing = missingMatterText()
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Não achei trechos nos materiais para “${target.title}”." +
                    (if (missing.isNotBlank()) "\n\n$missing" else "") + staleBodiesHint())),
                MessageOrigin.LOCAL)
            return
        }
        lastSection = target.title
        lastExampleKind = null
        lastWasDevelop = false
        pendingAsk = null
        _ideas.value = _ideas.value.filter { it.sectionTitle != target.title } + cards
        post(false, "ideas", ChatCodec.escMap(mapOf(
            "section" to target.title,
            "cards" to ChatCodec.cardsToJson(cards))),
            MessageOrigin.LOCAL)
    }

    private suspend fun answerExample(kindHint: String?, sectionHint: String?, raw: String) {
        if (needOutline()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Vincule um esboço primeiro — assim gero exemplos por seção. Toque no + para importar ou colar.")),
                MessageOrigin.LOCAL)
            return
        }
        val secs = outlineSections.value
        val exact = sectionHint?.let { h -> secs.firstOrNull { it.title == h } }
        val target = exact ?: when {
            sectionHint != null -> null
            secs.size == 1 -> secs.first()
            else -> null
        }
        if (target == null) {
            if (sectionHint == null && secs.size > 1) {
                val opts = secs.mapIndexed { i, s -> "${i + 1}. ${s.title}" }.joinToString("\n")
                pendingAsk = PendingAsk.Sections(secs.map { it.title })
                post(false, "text", ChatCodec.escMap(mapOf(
                    "text" to "Exemplo para qual seção? Diga o número ou o nome:\n$opts")),
                    MessageOrigin.LOCAL)
            } else {
                post(false, "text", ChatCodec.escMap(mapOf(
                    "text" to "Não achei a seção. Diga o nome dela como está no esboço.")),
                    MessageOrigin.LOCAL)
            }
            return
        }
        val idx = secs.indexOf(target)
        val neighbors = listOfNotNull(
            secs.getOrNull(idx - 1)?.title, secs.getOrNull(idx + 1)?.title)
        val kind = when (kindHint) {
            "intro" -> com.bettertalker.app.data.repo.CopilotRepository.ExampleKind.INTRO
            "illustration" -> com.bettertalker.app.data.repo.CopilotRepository.ExampleKind.ILLUSTRATION
            "conclusion" -> com.bettertalker.app.data.repo.CopilotRepository.ExampleKind.CONCLUSION
            "question" -> com.bettertalker.app.data.repo.CopilotRepository.ExampleKind.QUESTION
            else -> null
        }
        val scope = refScope()
        postSectionRefs(target)
        val cards = repo.exampleForSection(target, idx == 0, idx == secs.lastIndex, kind,
            neighbors, noteId, scope.keys.toList(), scope, childTitles(secs, idx))
        if (cards.isEmpty()) {
            val missing = missingMatterText()
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Não achei trechos nos materiais para “${target.title}”." +
                    (if (missing.isNotBlank()) "\n\n$missing" else "") + staleBodiesHint())),
                MessageOrigin.LOCAL)
            return
        }
        lastSection = target.title
        lastExampleKind = (kind ?: repo.kindFor(idx == 0, idx == secs.lastIndex, "")).name.lowercase()
        lastWasDevelop = false
        pendingAsk = null
        _ideas.value = _ideas.value.filter { it.sectionTitle != target.title } + cards
        post(false, "ideas", ChatCodec.escMap(mapOf(
            "section" to target.title,
            "cards" to ChatCodec.cardsToJson(cards))),
            MessageOrigin.LOCAL)
    }

    private fun exampleKindOf(hint: String?): com.bettertalker.app.data.repo.CopilotRepository.ExampleKind? =
        when (hint) {
            "intro" -> com.bettertalker.app.data.repo.CopilotRepository.ExampleKind.INTRO
            "illustration" -> com.bettertalker.app.data.repo.CopilotRepository.ExampleKind.ILLUSTRATION
            "conclusion" -> com.bettertalker.app.data.repo.CopilotRepository.ExampleKind.CONCLUSION
            "question" -> com.bettertalker.app.data.repo.CopilotRepository.ExampleKind.QUESTION
            else -> null
        }

    private suspend fun answerDevelop(sectionHint: String?, raw: String) {
        if (needOutline()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Vincule um esboço primeiro — assim desenvolvo cada parte. Toque no + para importar ou colar.")),
                MessageOrigin.LOCAL)
            return
        }
        val secs = outlineSections.value
        val exact = sectionHint?.let { h -> secs.firstOrNull { it.title == h } }
        val target = exact ?: when {
            sectionHint != null -> null
            secs.size == 1 -> secs.first()
            else -> null
        }
        if (target == null) {
            if (sectionHint == null && secs.size > 1) {
                val opts = secs.mapIndexed { i, s -> "${i + 1}. ${s.title}" }.joinToString("\n")
                pendingAsk = PendingAsk.Sections(secs.map { it.title })
                post(false, "text", ChatCodec.escMap(mapOf(
                    "text" to "Desenvolver qual parte? Diga o número ou o nome:\n$opts")),
                    MessageOrigin.LOCAL)
            } else {
                post(false, "text", ChatCodec.escMap(mapOf(
                    "text" to "Não achei a seção. Diga o nome dela como está no esboço.")),
                    MessageOrigin.LOCAL)
            }
            return
        }
        val idx = secs.indexOf(target)
        val neighbors = listOfNotNull(
            secs.getOrNull(idx - 1)?.title, secs.getOrNull(idx + 1)?.title)
        val kind = exampleKindOf(ChatIntent.exampleKindHint(raw)?.takeIf { it != "any" })
        val scope = refScope()
        postSectionRefs(target)
        val cards = repo.exampleForSection(target, idx == 0, idx == secs.lastIndex, kind,
            neighbors, noteId, scope.keys.toList(), scope, childTitles(secs, idx))
        if (cards.isEmpty()) {
            val missing = missingMatterText()
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Não achei trechos nos materiais para “${target.title}”." +
                    (if (missing.isNotBlank()) "\n\n$missing" else "") + staleBodiesHint())),
                MessageOrigin.LOCAL)
            return
        }
        lastSection = target.title
        lastExampleKind = null
        lastWasDevelop = true
        pendingAsk = null
        _ideas.value = _ideas.value.filter { it.sectionTitle != target.title } + cards
        post(false, "ideas", ChatCodec.escMap(mapOf(
            "section" to target.title,
            "cards" to ChatCodec.cardsToJson(cards))),
            MessageOrigin.LOCAL)
    }

    /**
     * "Me guie" — orienta o fluxo seção-a-seção REAL (substitui o guia
     * legado, que iterava `outlineSections` e não trocava o escopo).
     */
    private suspend fun startGuided() {
        if (guideSections.value.isEmpty()) {
            post(
                false,
                "text",
                ChatCodec.escMap(mapOf(
                    "text" to "Abra um tópico no editor e use a barra do topo " +
                        "(←/→ para navegar, Aprovar para liberar o avanço)."
                )),
            )
            return
        }
        post(
            false,
            "text",
            ChatCodec.escMap(mapOf(
                "text" to "Use a barra do topo: ←/→ para navegar, “Aprovar” para " +
                    "liberar o avanço e “próximo” quando a seção estiver aprovada."
            )),
        )
    }

    /**
     * T4 — composição local. O legado MediaPipe foi removido; a geração
     * acontece pelo provider remoto (DeepSeek, rota unificada). Sem
     * provedor disponível, responde orientação honesta (determinístico).
     */
    private suspend fun answerCompose() {
        if (needOutline()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Vincule um esboço primeiro. Toque no + para importar ou colar.")))
            return
        }
        post(false, "text", ChatCodec.escMap(mapOf(
            "text" to "Para compor texto, configure a chave do DeepSeek na tela Modelo IA.")))
    }

    /** Últimas trocas resumidas em 1 linha para o prompt RAG. */
    private suspend fun recentHistory(): List<String> {
        return try {
            val nid = noteId ?: return emptyList()
            val titles = db.speechSectionDao().forNote(nid).associate { it.id to it.title }
            db.chatDao().all(nid).takeLast(8).map { e ->
                val who = if (e.fromMe) "você" else "copilot"
                val t = com.bettertalker.app.data.copilot.readableChatTurnSummary(
                    e.kind, e.payload, 120
                )
                "$who: " + com.bettertalker.app.data.copilot.labelChatTurn(
                    t, e.sectionId, e.sectionId?.let { titles[it] }
                )
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    private suspend fun answerSummarize() {
        if (needOutline()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Vincule um esboço primeiro para eu resumir com contexto.")),
                MessageOrigin.LOCAL)
            return
        }
        // resume a NOTA (o chat não tem campo de busca; _query ficaria sempre vazio)
        val scope = refScope()
        val hits = repo.askScoped(_noteText.value.take(500).ifBlank { "discurso" }, noteId,
            extraIds = scope.keys.toList(), extraLabels = scope)
        val s = repo.summary(hits)
        _summary.value = s
        post(false, "text", ChatCodec.escMap(mapOf("text" to s)), MessageOrigin.LOCAL)
    }

    private suspend fun answerCheckRefs() {
        val nid = noteId
        // Fase 1: mesma lista unificada do checklist (título, mdText, esboço,
        // seções e subpontos) — não só _noteText + outlines.refsJson.
        val refs = if (nid == null) NoteRefs.EMPTY else repo.collectNoteRefs(
            noteId = nid,
            noteText = _noteText.value,
            outlineRefsJson = outlines.get(nid)?.refsJson.orEmpty(),
            noteTitle = _noteTitle.value,
        )
        val statuses = repo.checkRefsList(refs.publications)
        _refs.value = statuses
        if (statuses.isEmpty()) {
            val bibleHint = if (refs.bibles.isNotEmpty()) {
                " A nota também cita ${refs.bibles.size} referência(s) bíblica(s); " +
                    "veja o checklist Fontes no editor."
            } else ""
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Não encontrei menções a publicações na nota, no esboço, " +
                    "nas seções ou nos subpontos (ex: Sentinela, Despertai!, be, th)." +
                    bibleHint)))
            return
        }
        post(false, "refs", ChatCodec.escMap(mapOf(
            "title" to "Referências da nota",
            "text" to "Referências da nota",
            "detected" to RefDetector.detectedToJson(
                statuses.map { it.ref }))))
    }

    /**
     * Diz exatamente o que falta: matéria citada (não baixada) + bases.
     * Nunca manda "baixar" o que já está pronto.
     */
    private suspend fun missingMatterText(): String {
        val nid = noteId
        // Fase 1: usa o checklist completo (nota + esboço + seções/subpontos)
        // e distingue edição ausente de trecho ausente.
        val sources = if (nid == null) null else repo.noteSources(
            noteId = nid,
            outlineRefsJson = outlines.get(nid)?.refsJson.orEmpty(),
            noteText = _noteText.value,
            noteTitle = _noteTitle.value,
        )
        val missingEditions = sources?.sources
            ?.filter { it.status == SourceStatus.EDITION_MISSING }
            .orEmpty()
        val missingTexts = sources?.sources
            ?.filter { it.status == SourceStatus.TEXT_NOT_FOUND }
            .orEmpty()
        val missingBases = repo.missingBases().map { repo.baseTitle(it) }
        val parts = mutableListOf<String>()
        if (missingEditions.isNotEmpty()) {
            parts += "Falta baixar a matéria citada: " +
                missingEditions.take(3).joinToString("; ") { it.ref } + "."
        }
        if (missingTexts.isNotEmpty()) {
            parts += "A edição está no acervo, mas o trecho não foi encontrado: " +
                missingTexts.take(3).joinToString("; ") { it.ref } + "."
        }
        if (missingBases.isNotEmpty()) {
            parts += "Faltam as bases: ${missingBases.joinToString("; ")}."
        }
        return parts.joinToString("\n")
    }

    /** Esboço antigo (seções sem texto)? Sugere trazer o conteúdo da nota. */
    private fun staleBodiesHint(): String =
        if (outlineSections.value.isNotEmpty() && outlineSections.value.all { it.body.isBlank() }) {
            "\n\nAs seções estão sem texto — diga “sincronizar” para trazer o conteúdo da nota."
        } else ""

    private suspend fun answerInsert(index: Int?) {
        val cards = lastIdeaCards()
        if (cards.isEmpty()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Ainda não gerei ideias. Peça “ideias para …” primeiro.")))
            return
        }
        if (index == null || index !in cards.indices) {
            pendingAsk = PendingAsk.Insert(cards.size)
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Qual delas? Diga o número (1 a ${cards.size}).")))
            return
        }
        val card = cards[index]
        pendingAsk = null
        insert(card, card.body, null)
        val dest = card.sectionTitle.ifBlank { null }?.let { " em “$it”" } ?: ""
        post(false, "text", ChatCodec.escMap(mapOf(
            "text" to "Inserido “${card.title}” na nota$dest. ✔")))
    }

    private suspend fun answerSections() {
        val nid = noteId
        if (nid == null || needOutline()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Nenhum esboço vinculado. Toque no + para importar ou colar.")))
            return
        }
        val o = outlines.get(nid)
        val secs = if (o != null) OutlineParser.fromJson(o.sectionsJson) else outlineSections.value
        if (secs.isEmpty()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "O esboço vinculado está vazio.")))
            return
        }
        val title = o?.title?.ifBlank { "Esboço" } ?: "Esboço"
        pendingAsk = PendingAsk.Sections(secs.map { it.title })
        post(false, "sections", ChatCodec.escMap(mapOf(
            "title" to "$title — toque em Gerar ou diga o número:",
            "items" to ChatCodec.sectionsToJson(
                secs.map { ChatCodec.SecItem(it.title, it.minutes, it.level) }))))
    }

    private suspend fun answerOutlineRefs() {
        val nid = noteId
        if (nid == null || needOutline()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Nenhum esboço vinculado. Toque no + para importar ou colar.")))
            return
        }
        val refsJson = outlines.get(nid)?.refsJson.orEmpty()
        val statuses = repo.outlineRefs(refsJson)
        if (statuses.isEmpty()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "O esboço não cita publicações para verificar.")))
            return
        }
        post(false, "refs", ChatCodec.escMap(mapOf(
            "title" to "Referências do esboço",
            "text" to "Referências do esboço",
            "detected" to RefDetector.detectedToJson(statuses.map { it.ref }))))
    }

    private suspend fun answerSync() {
        val nid = noteId
        if (nid == null || needOutline()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Nenhum esboço vinculado. Toque no + para importar ou colar.")))
            return
        }
        val result = outlines.refreshFromMarkdown(nid, _noteText.value, insertedTitles)
        val parts = mutableListOf<String>()
        if (result.updated.isNotEmpty()) {
            parts += "Atualizei ${result.updated.size} ${if (result.updated.size == 1) "seção" else "seções"} ✓"
        }
        if (result.missing.isNotEmpty()) {
            parts += "Não achei na nota (mantidas): ${result.missing.joinToString("; ")}."
        }
        if (parts.isEmpty() && result.added.isEmpty()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Esboço e nota já estão iguais. ✓")))
            return
        }
        if (parts.isNotEmpty()) {
            post(false, "text", ChatCodec.escMap(mapOf("text" to parts.joinToString("\n"))))
        }
        askNextNew(nid, result.added)
    }

    /** Pergunta pelos tópicos novos um a um (sim/não). */
    private suspend fun askNextNew(nid: String, remaining: List<String>) {
        val next = remaining.firstOrNull() ?: return
        pendingConfirm = {
            outlines.addTopics(nid, listOf(next))
            postText("“$next” entrou para o esboço. ✓")
            askNextNew(nid, remaining.drop(1))
        }
        post(false, "text", ChatCodec.escMap(mapOf(
            "text" to "Adiciono “$next” como tópico? (sim/não)")))
    }

    private suspend fun answerUnlink() {
        val nid = noteId ?: return
        if (!repo.hasOutline(nid)) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Já não há esboço vinculado.")))
            return
        }
        unlinkNow()
        lastSection = null
        lastExampleKind = null
        pendingAsk = null
        pendingConfirm = null
        syncSuggestKey = null
        post(false, "text", ChatCodec.escMap(mapOf(
            "text" to "Esboço desvinculado. Toque no + para anexar outro.")))
    }

    private suspend fun answerBases() {
        val missing = repo.missingBases()
        if (missing.isEmpty()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Bases prontas ✓ — Beneficie-se e Melhore já estão baixadas.")))
            return
        }
        post(false, "bases", ChatCodec.escMap(mapOf(
            "text" to "Faltam estas bases:",
            "slots" to missing.joinToString(","))))
    }

    // ---------- importação / cola do esboço ----------

    fun clearDraft() {
        _draft.value = emptyList()
        _draftName.value = ""
        _draftTitle.value = ""
        _draftTotal.value = null
        _draftPreamble.value = ""
        _dropped.value = 0
        _merges.value = emptyList()
        dismissedMerges.clear()
        _candTexts.value = emptyList()
        _previewRefsJson.value = "[]"
        refreshDraftMessage()
    }

    /** Recalcula fusões do draft atual (chamado após qualquer mutação). */
    private fun refreshMerges() {
        val cur = _draft.value
        val cands = cur.mapIndexed { i, d ->
            PastedOutlineAnalyzer.Candidate(d.title, i, d.included)
        }
        _merges.value = PastedOutlineAnalyzer.suggestMerges(cands)
            .filterNot { dismissedMerges.contains(mergeKey(cur[it.a].title, cur[it.b].title)) }
    }

    private fun mergeKey(a: String, b: String): String {
        val pair = listOf(
            com.bettertalker.app.data.util.normalizeText(a),
            com.bettertalker.app.data.util.normalizeText(b)
        ).sorted()
        return pair.joinToString("||")
    }

    /**
     * Importa DOCX/PDF/JWPUB como esboço.
     *
     * [autoLink] (FAB da Home): além do draft no chat, VINCULA na hora — a
     * nota abre com as seções (Introdução + corpos + Conclusão) no editor. No
     * picker do editor fica false: o usuário revisa o draft no chat e clica
     * "Vincular" quando quiser.
     */
    fun importOutlineFile(uri: Uri, autoLink: Boolean = false) = viewModelScope.launch {
        try {
            val preview = outlines.previewFile(uri)
            val importWarning = com.bettertalker.app.data.util.PublicationFormatPolicy
                .s34Warning(detectKind(preview.fileName).ext)
            if (importWarning != null) {
                _importNotice.value = importWarning
                // No caminho Home→editor o aviso aparece no editor; no chat,
                // também fica registrado na conversa.
                if (!autoLink) postText("_${importWarning}_")
            }
            _draftName.value = preview.fileName
            _draftTitle.value = preview.parsed.title
            _draftTotal.value = preview.parsed.totalMinutes
            _draft.value = preview.parsed.sections.map { DraftSection(it.title, it.minutes, true, it.body, it.level) }
            _draftPreamble.value = preview.parsed.preamble
            _previewRefsJson.value = preview.refsJson
            syncDraftMessage()
            // T1 (Bug #8): S-34 importado precisa persistir na estrutura
            // (s34_*), não só no draft legado. Nunca derruba o import.
            persistS34FromImport(uri, preview.fileName)
            // Paridade com o "Colar e Pronto": Home cria as seções na hora.
            if (autoLink) linkDraft()
        } catch (e: ImportException) {
            // T2: falha de import visível (nada de silêncio).
            android.util.Log.i("Import", "falha no import: reason=${e.reason}")
            postText(importFailureMessage(e))
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            android.util.Log.w("Import", "falha inesperada no import: ${e.javaClass.simpleName}")
            postText(importFailureMessage(e))
        }
    }

    /**
     * T1 (Bug #8) — roda o [S34ImportHook] no import via chat.
     *
     * O hook exige a identidade de um attachment; criamos/reutilizamos um
     * vinculado à nota (indexed=false: o S-34 é estrutura, não publicação
     * indexada) para que a busca estrutural (`structuralFor`) o encontre.
     * O texto bruto é re-extraído do URI (o preview não o expõe).
     */
    private suspend fun persistS34FromImport(uri: Uri, fileName: String) {
        val nid = noteId
        if (nid == null) {
            android.util.Log.i("S34Import", "chat import: sem nota em foco; S-34 não persistido")
            return
        }
        val kind = try {
            detectKind(fileName)
        } catch (_: Exception) {
            android.util.Log.i("S34Import", "chat import: kind não detectado ($fileName)")
            return
        }
        if (!DocExtractors.supports(kind)) {
            android.util.Log.i("S34Import", "chat import: kind não suportado ($kind)")
            return
        }
        val raw = try {
            // Fase 0: cópia + extração fora da Main (pode ser arquivo grande).
            kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                val tmp = java.io.File(app.cacheDir, "s34-${System.currentTimeMillis()}-$fileName")
                try {
                    val copied = app.contentResolver.openInputStream(uri)?.use { ins ->
                        tmp.outputStream().use { out -> ins.copyTo(out) }
                        true
                    } ?: false
                    if (!copied) {
                        android.util.Log.i("S34Import", "chat import: cópia falhou ($fileName)")
                        return@withContext null
                    }
                    DocExtractors.extract(app, tmp, kind)
                } finally {
                    tmp.delete()
                }
            }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            android.util.Log.i(
                "S34Import",
                "chat import: extração falhou (${e.javaClass.simpleName})"
            )
            null
        } ?: return
        if (raw.isBlank() || !S34Detector.isS34(raw, fileName)) {
            // Normal para esboços que não são S-34: segue só com o draft legado.
            android.util.Log.i("S34Import", "chat import: não é S-34 (segue só o draft)")
            return
        }
        val existing = db.attachmentDao().all()
            .firstOrNull { it.noteId == nid && it.fileName == fileName }
        val attId = existing?.id ?: newId("att")
        if (existing == null) {
            db.attachmentDao().upsert(
                AttachmentEntity(
                    id = attId,
                    noteId = nid,
                    fileName = fileName,
                    kind = kind.name.lowercase(),
                    sizeBytes = raw.length.toLong(),
                    appPath = "",
                    indexed = false,
                    addedAt = System.currentTimeMillis(),
                    status = "ready",
                )
            )
        }
        val outcome = S34ImportHook.onExtracted(db.s34Dao(), attId, raw, fileName = fileName)
        android.util.Log.i("S34Import", "chat import outcome=$outcome attachment=$attId")
        if (outcome is S34ImportHook.Outcome.Saved) {
            com.bettertalker.app.data.cloud.SyncScheduler.requestSync(app)
        }
        if (outcome is S34ImportHook.Outcome.ParseFailed) {
            // T2: detectado como S-34 mas sem estrutura extraível — visível.
            postText(S34_PARSE_FAILURE_MESSAGE)
        }
    }

    fun pasteOutline(text: String) = viewModelScope.launch {
        // Fase A: normaliza UMA vez e consome o cérebro único (o mesmo do FAB).
        val normalized = PasteTextNormalizer.normalize(text)
        val plan = planPaste(normalized)
        when (val kind = plan.kind) {
            is PasteKind.VmTalk,
            is PasteKind.VmDemo -> {
                applyVmPastePlan(plan)
                return@launch
            }
            is PasteKind.VmRejected -> {
                postText(plan.notice ?: vmRejectionMessage(kind.parts))
                return@launch
            }
            is PasteKind.S34,
            is PasteKind.FreeText -> Unit
        }
        // v2.7.5 (Fix 1): apostila inline = 1 seção com N pontos no body.
        val inline = PastedOutlineAnalyzer.inlineApostila(normalized)
        if (inline != null) {
            _candTexts.value = inline.points
            _draft.value = listOf(DraftSection(inline.title, inline.minutes, true, inline.body, 0))
            _dropped.value = 0
            dismissedMerges.clear()
            refreshMerges()
            _draftName.value = "texto colado"
            _draftTitle.value = inline.title
            _draftTotal.value = inline.minutes
            _previewRefsJson.value = RefDetector.detectedToJson(RefDetector.detect(normalized))
            syncDraftMessage()
            return@launch
        }
        val (titled, rest) = PastedOutlineAnalyzer.splitTitle(normalized)
        val (cands, droppedCount) = PastedOutlineAnalyzer.candidates(rest.ifBlank { normalized })
        if (cands.isEmpty()) {
            return@launch
        }
        _candTexts.value = cands.map { it.text }
        // corpos: subtópicos e conteúdo entre tópicos viram corpo da seção
        val bodies = PastedOutlineAnalyzer.bodies(cands)
        _draft.value = cands.mapIndexed { i, c ->
            DraftSection(c.text, null, c.suggested, bodies.getOrNull(i).orEmpty(), c.level)
        }
        _dropped.value = droppedCount
        dismissedMerges.clear()
        refreshMerges()
        _draftName.value = "texto colado"
        _draftTitle.value = titled ?: cands.firstOrNull()?.text?.take(60) ?: "Esboço"
        _draftTotal.value = null
        _previewRefsJson.value = RefDetector.detectedToJson(RefDetector.detect(normalized))
        syncDraftMessage()
    }

    fun updateDraftTitle(i: Int, t: String) {
        val cur = _draft.value.toMutableList()
        if (i !in cur.indices) return
        cur[i] = cur[i].copy(title = t)
        _draft.value = cur
        refreshMerges()
        refreshDraftMessage()
    }

    fun setDraftTitle(t: String) { _draftTitle.value = t }
    fun setDraftTotal(m: Int?) { _draftTotal.value = m }

    fun updateDraftMinutes(i: Int, m: Int?) {
        val cur = _draft.value.toMutableList()
        if (i !in cur.indices) return
        cur[i] = cur[i].copy(minutes = m)
        _draft.value = cur
        refreshDraftMessage()
    }

    fun toggleDraftInclude(i: Int) {
        val cur = _draft.value.toMutableList()
        if (i !in cur.indices) return
        cur[i] = cur[i].copy(included = !cur[i].included)
        _draft.value = cur
        refreshDraftMessage()
    }

    fun removeDraft(i: Int) {
        val cur = _draft.value.toMutableList()
        if (i !in cur.indices) return
        cur.removeAt(i)
        _draft.value = cur
        refreshMerges()
        refreshDraftMessage()
    }

    fun acceptMerge(a: Int, b: Int) {
        val cur = _draft.value.toMutableList()
        if (a !in cur.indices || b !in cur.indices || a == b) return
        val ma = cur[a].minutes
        val mb = cur[b].minutes
        val la = cur[a].level
        val lb = cur[b].level
        val merged = DraftSection(
            PastedOutlineAnalyzer.mergeTitles(cur[a].title, cur[b].title),
            if (ma != null && mb != null) ma + mb else (ma ?: mb),
            included = cur[a].included || cur[b].included,
            body = listOf(cur[a].body, cur[b].body).filter { it.isNotBlank() }.joinToString("\n"),
            level = minOf(la, lb)
        )
        val lo = minOf(a, b)
        cur[lo] = merged
        cur.removeAt(maxOf(a, b))
        _draft.value = cur
        refreshMerges()
        refreshDraftMessage()
    }

    fun dismissMerge(a: Int, b: Int) {
        val cur = _draft.value
        if (a !in cur.indices || b !in cur.indices) return
        dismissedMerges += mergeKey(cur[a].title, cur[b].title)
        refreshMerges()
        refreshDraftMessage()
    }

    /** Recria a mensagem do draft (apaga a anterior): feedback inline na conversa. */
    private var lastDraftMsgId: String? = null

    /** Recria a mensagem do draft in-place (mesmo id): a bolha não pisca e o foco fica. */
    private var draftSyncJob: Job? = null

    private fun refreshDraftMessage() {
        // debounce: digitar no título não reposta a cada tecla
        draftSyncJob?.cancel()
        draftSyncJob = viewModelScope.launch {
            delay(800)
            syncDraftMessage()
        }
    }

    private suspend fun syncDraftMessage() {
        val nid = noteId ?: return
        val items = _draft.value
        if (items.isEmpty()) {
            lastDraftMsgId?.let { id ->
                try {
                    db.chatDao().delete(id)
                } catch (_: Exception) {
                }
                lastDraftMsgId = null
            }
            return
        }
        // in-place quando já existe (REPLACE): LazyColumn mantém a bolha e o foco
        val id = lastDraftMsgId ?: newId("msg")
        db.chatDao().put(
            ChatEntity(id, nid, false, "draft",
                ChatCodec.draftToJson(_draftTitle.value, items),
                System.currentTimeMillis())
        )
        lastDraftMsgId = id
    }

    fun linkDraft() = viewModelScope.launch {
        val nid = noteId ?: return@launch
        val sections = _draft.value.filter { it.included && it.title.isNotBlank() }
            .mapIndexed { i, d -> OutlineSection(d.title.trim(), d.minutes, i, d.body, d.level) }
        if (sections.size < 2) {
            return@launch
        }
        try {
            outlines.link(
                nid, _draftName.value.ifBlank { "esboço" }, _draftTitle.value,
                _draftTotal.value, sections, _previewRefsJson.value, _draftPreamble.value
            )
        } catch (_: Exception) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Não consegui vincular o esboço. Tente de novo.")))
            return@launch
        }

        // 3.2.3c: converte e persiste seções + sub-pontos do esboço.
        // Best-effort: falha aqui é silenciosa e não afeta o fluxo principal
        // (link já concluído). Débito documentado em
        // buildOutlineConversion.
        try {
            val conversion = buildOutlineConversion(
                title = _draftTitle.value,
                totalMinutes = _draftTotal.value,
                sections = sections,
                preamble = _draftPreamble.value,
                noteId = nid,
            )
            // F5c: persist devolve o total de seções persistidas (contagem);
            // a validação segue informativa e o EditorViewModel revalida ao
            // observar as seções, mostrando o aviso quando a nota abrir.
            outlineImportService.persist(
                conversion,
                com.bettertalker.app.domain.speech.DiscourseType.S34_DISCOURSE,
            )
        } catch (_: Exception) {
            // silencioso por design (apenas erros de persistência; validação não lança)
        }

        val refsJson = _previewRefsJson.value
        val theme = _draftTitle.value.trim()
        clearDraft()
        pendingAsk = null
        pendingConfirm = null
        lastSection = null
        // tema do esboço vira título da nota (anuncia; entrega via titleEvent)
        if (theme.isNotBlank() && theme != _noteTitle.value) {
            _titleEvent.value = theme
        }
        post(false, "text", ChatCodec.escMap(mapOf(
            "text" to "Esboço vinculado ✓ (${sections.size} seções)." +
                (if (theme.isNotBlank()) "\nTítulo da nota: “$theme”." else "") +
                " Peça ideias por seção ou pergunte sobre um tema.")))
        // auto-verificação: só anuncia se faltar ref (direciona ao download)
        val missing = repo.outlineRefs(refsJson).filter { !it.resolved }
        if (missing.isNotEmpty()) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "O esboço cita ${missing.size} ${if (missing.size == 1) "publicação que ainda não está" else "publicações que ainda não estão"} baixada(s). Baixe no site para eu citar a matéria:")))
            post(false, "refs", ChatCodec.escMap(mapOf(
                "title" to "Referências do esboço",
                "text" to "Referências do esboço",
                "detected" to RefDetector.detectedToJson(missing.map { it.ref }))))
        }
        // Onboarding F2a: o estado mudou (esboço vinculado) — revalida o banner.
        viewModelScope.launch { refreshReadiness() }
    }

    /** Título da nota (tema do esboço manda): entregue ao editor via MainActivity. */
    private val _titleEvent = MutableStateFlow<String?>(null)
    val titleEvent = _titleEvent.asStateFlow()
    fun consumeTitle() { _titleEvent.value = null }

    fun unlinkOutline() = viewModelScope.launch { unlinkNow() }

    /** Lógica compartilhada com o chat. */
    private suspend fun unlinkNow() {
        val nid = noteId ?: return
        outlines.unlink(nid)
        _ideas.value = emptyList()
    }

    /** Resolve as referências citadas no esboço contra os anexos atuais. */
    fun refreshOutlineRefs() = viewModelScope.launch {
        val o = _outlineInfo.value
        if (o == null || o.refsJson.isBlank()) {
            _outlineRefs.value = null
            return@launch
        }
        _outlineRefs.value = repo.outlineRefs(o.refsJson)
    }

    /** Verifica referências da nota sob demanda: edição exata baixada ou faltando. */
    fun checkRefs(noteText: String) = viewModelScope.launch {
        _refsBusy.value = true
        _refs.value = repo.checkRefs(noteText)
        _refsBusy.value = false
    }

    fun consumeDlError() { _dlError.value = "" }
    fun consumeImportNotice() { _importNotice.value = null }

    /**
     * Baixa a edição em 1 toque via arquivo direto da API oficial.
     * Retorna true se enfileirou (placeholder "Baixando…" criado),
     * false se deve abrir a página (chamador abre openDownload).
     */
    suspend fun downloadEdition(st: RefDetector.RefStatus): Boolean {
        if (st.apiPub == null && st.probePub == null) return false
        return kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            _busy.value = true
            try {
                val direct = if (st.apiPub != null) {
                    com.bettertalker.app.data.util.JwMediaApi.resolveFile(st.apiPub, st.apiIssue)
                } else {
                    // numerada sem código derivável: sonda os meses do ano em paralelo
                    com.bettertalker.app.data.util.JwMediaApi.probeIssueFile(st.probePub!!, st.probeYear!!)
                } ?: return@withContext false.also { _busy.value = false }
                val lib = com.bettertalker.app.data.repo.LibraryRepository(app, db)
                val existing = lib.findExistingByName(direct.fileName)
                if (existing != null) {
                    kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) {
                        android.widget.Toast.makeText(
                            app,
                            "Já no acervo: ${direct.fileName}",
                            android.widget.Toast.LENGTH_LONG,
                        ).show()
                    }
                    return@withContext true.also { _busy.value = false }
                }
                val ph = lib.insertPlaceholder(direct.fileName)
                if (ph == null) {
                    _dlError.value = com.bettertalker.app.data.util.PublicationFormatPolicy
                        .downloadBlockedReason(direct.fileName)
                        ?: "Não foi possível preparar o download."
                    return@withContext false.also { _busy.value = false }
                }
                val dmId = com.bettertalker.app.ui.jw.DownloadHelper.enqueue(app, direct.url, direct.fileName)
                if (dmId == null) {
                    _dlError.value = "Não foi possível iniciar o download."
                    return@withContext false.also { _busy.value = false }
                }
                lib.bindDownload(ph, dmId, direct.url)
                lib.enqueueRegisterDownload(dmId, direct.fileName, ph)
                kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) {
                    android.widget.Toast.makeText(
                        app,
                        "Baixando ${direct.format} — acompanhe na Biblioteca",
                        android.widget.Toast.LENGTH_LONG
                    ).show()
                }
                true.also { _busy.value = false }
            } catch (_: Exception) {
                _busy.value = false
                false
            }
        }
    }

    // ---------- T1 (voz): STT nativo (SpeechRecognizer, pt-BR) ----------

    private val speechRecognizer: com.bettertalker.app.data.voice.SpeechRecognizerManager by lazy {
        com.bettertalker.app.data.voice.SpeechRecognizerManager(app)
    }

    /** Estado da entrada por voz (Idle/Listening/Processing/Result/Error). */
    val voiceState: StateFlow<com.bettertalker.app.data.voice.VoiceInputState> =
        speechRecognizer.state

    /** Aviso único de fallback do STT (snackbar, não mensagem). */
    val voiceNotice: StateFlow<String?> = speechRecognizer.notice

    /** Abre o microfone (a UI pede a permissão antes). P0: TTS para antes. */
    fun startVoiceInput() {
        textToSpeech.stop()
        viewModelScope.launch {
            val preferOnDevice = runCatching { settings.sttOnDevice.first() }
                .getOrDefault(true)
            speechRecognizer.start(preferOnDevice = preferOnDevice)
        }
    }

    /** Limpa o aviso de fallback depois do snackbar. */
    fun consumeVoiceNotice() = speechRecognizer.consumeNotice()

    /** Conclui a escuta e pede a transcrição (quadrado-stop). */
    fun finishVoiceInput() = speechRecognizer.finish()

    /** Cancela sem transcrever (botão X). */
    fun cancelVoiceInput() = speechRecognizer.cancel()

    // ---------- T2 (Fase 2): materializar a estrutura ("insira tudo") ----------

    /**
     * Prévia da estrutura emitida pelo modelo, aguardando confirmação.
     * Volátil (não persiste); null = sem prévia pendente.
     */
    data class StructurePreview(
        val sections: List<com.bettertalker.app.data.export.StructureSection>,
        val hasExisting: Boolean,
    )

    private val _structurePreview =
        MutableStateFlow<StructurePreview?>(null)
    val structurePreview: StateFlow<StructurePreview?> = _structurePreview.asStateFlow()

    fun dismissStructurePreview() {
        _structurePreview.value = null
    }

    /**
     * Pede ao modelo a estrutura completa em Markdown canônico e abre a
     * prévia (sem persistir). O histórico — com a memória da construção — é
     * a fonte; no modo colar, o esboço colado COMPLEMENTA o contexto
     * (T1/Fase 2.2). Sem RAG/dossiê.
     */
    private suspend fun requestApplyStructure(history: List<ChatTurn>) {
        detachStructuredProgress()
        val nid = noteId ?: return
        val remote = providerSource.resolveRemote(settings, app)
        if (!providerSource.useRemoteRoute(remote)) {
            postText("Configure a chave de IA na tela Modelo IA para gerar a estrutura.")
            return
        }
        // #streaming-fix: parcial da rota anterior não contamina a estrutura.
        resetLocalProgress()
        _runState.value = ChatRunState.Generating
        try {
            val provider = providerSource.createFor(remote, app)
            // C1: orçamento pelo total de minutos/seções e divisão ANTES do
            // teto. Acima de 30 min a resposta única é proibida: o modelo
            // recebe os títulos de cada parte e o app une na ordem.
            val existingSections = db.speechSectionDao().forNote(nid).map { it.toDomain() }
            val structuralMinutes = _lastS34Document?.sections
                ?.mapNotNull { it.minutes }
                ?.takeIf { it.isNotEmpty() }
                ?.sum()
            val overviewMinutes = lastDossier?.overview
                ?.sumOf { it.minutes }
                ?.takeIf { it > 0 }
            val existingMinutes = existingSections.sumOf { it.minutes }.takeIf { it > 0 }
            val totalMinutes = structuralMinutes ?: overviewMinutes ?: existingMinutes
            val titles = buildList {
                _lastS34Document?.sections?.forEach { add(it.title) }
                if (isEmpty()) lastDossier?.overview?.forEach { add(it.title) }
                if (isEmpty()) existingSections.forEach { add(it.title) }
            }.filter { it.isNotBlank() }.distinct()
            val plan = OutputBudget.structure(
                totalMinutes = totalMinutes,
                sectionCount = titles.size.coerceAtLeast(1),
                sourceChars = pasteBuffer?.length ?: 0,
            )
            // Intro/conclusão não precisam estar no S-34; a divisão as reserva
            // para a primeira/última parte e evita título duplicado.
            val bodyTitles = titles.filterNot {
                it.contains("INTRODU", ignoreCase = true) ||
                    it.contains("CONCLUS", ignoreCase = true)
            }
            val groups = OutputBudget.splitStructureTitles(bodyTitles, plan.parts)
            val messages = if (groups.size > 1) {
                groups.mapIndexed { index, group ->
                    val partTitles = buildList {
                        if (index == 0) add("INTRODUÇÃO")
                        addAll(group)
                        if (index == groups.lastIndex) add("CONCLUSÃO")
                    }
                    com.bettertalker.app.data.copilot.applyStructurePartMessage(
                        pastedOutline = pasteBuffer,
                        part = index + 1,
                        parts = groups.size,
                        titles = partTitles,
                    )
                }
            } else {
                listOf(com.bettertalker.app.data.copilot.applyStructureMessage(pasteBuffer))
            }
            val responses = mutableListOf<com.bettertalker.app.data.llm.LlmResponse>()
            messages.forEachIndexed { index, structureMessage ->
                val res = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                    provider.generate(
                        com.bettertalker.app.data.llm.LlmRequest(
                            text = "",
                            action = com.bettertalker.app.data.llm.LlmAction.CHAT,
                            message = structureMessage,
                            history = history,
                            isFirstMessage = false,
                            maxOutputTokens = plan.maxTokens,
                            maxOutputTokensCap = OutputBudget.STRUCTURE_MAX,
                        )
                    )
                }
                responses += res
                android.util.Log.i(
                    "CopilotLLM",
                    generationTelemetry(
                        route = if (messages.size > 1) {
                            "structure-${index + 1}/${messages.size}"
                        } else {
                            "structure"
                        },
                        text = res.text,
                        budget = res.meta.budget,
                        finishReason = res.meta.finishReason,
                        truncated = res.meta.finishReason == "length",
                        thinking = res.meta.thinking,
                        attempts = res.meta.attempts,
                        retries = res.meta.retries,
                    ).line(),
                )
                if (res.text.isBlank()) {
                    postText("Não consegui gerar a estrutura (parte ${index + 1}). Tente de novo.")
                    return
                }
            }
            val combinedText = responses.joinToString("\n\n") { it.text }
            val anyCut = responses.any { it.meta.finishReason == "length" }
            // #7e: gate de groundedness — o esboço colado, o dossiê e o S-34
            // permanecem como contexto de fidelidade; apenas refs efetivamente
            // recuperadas do dossiê entram como evidência documental.
            val documentarySources = lastDossier?.let {
                com.bettertalker.app.data.copilot.recoveredDocumentsFromDossier(it)
            }.orEmpty()
            val structuralContext = buildList {
                pasteBuffer?.takeIf { it.isNotBlank() }?.let { add(it) }
                lastDossier?.let {
                    // 1C.2.0: contexto sem abordagem/memória.
                    add(dossierPromptBuilder.buildEvidenceBlock(it, includeSpeakerNote = false))
                }
                _lastS34Document?.let { addAll(s34StructuralContext(it)) }
                existingSections.forEach {
                    add(com.bettertalker.app.data.edit.stripHtmlToText(it.contentHtml))
                }
            }.filter { it.isNotBlank() }
            val verified = verifyGeneratedText(
                text = combinedText,
                documentarySources = documentarySources,
                structuralExtras = structuralContext,
            )
            if (verified.text.isBlank()) {
                postText(verified.notice
                    ?: "Texto sem fonte verificável; nada foi aplicado.")
                return
            }
            if (verified.metrics.hasFlags) {
                val strictChars = verified.text
                    .removeSuffix(GroundednessVerifier.REMOVAL_NOTICE).length
                android.util.Log.i(
                    "CopilotLLM",
                    "verifier structure: flags=${verified.metrics.summary()} " +
                        "flaggedChars=${verified.metrics.flaggedChars} " +
                        "strictChars=$strictChars",
                )
            }
            // #7e-fix: o aviso do verificador não entra no markdown — é
            // postado como mensagem no chat.
            val (cleanText, removalNotice) = stripRemovalNotice(verified.text)
            val sections = com.bettertalker.app.data.export.parseStructureMarkdown(cleanText)
            if (sections.isEmpty()) {
                postText("Não consegui extrair a estrutura da resposta. Tente de novo.")
                return
            }
            val hasExisting = existingSections.isNotEmpty()
            _structurePreview.value = StructurePreview(sections, hasExisting)
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Estrutura pronta (${sections.size} partes) — revise e confirme no painel.")))
            if (anyCut) {
                postText(
                    "Aviso: uma parte da estrutura chegou ao limite de tokens e pode " +
                        "estar incompleta. Revise a prévia antes de aplicar ou tente de novo."
                )
            }
            if (removalNotice != null) {
                postText(removalNotice)
            }
            verified.notice?.let { postText(it) }
        } catch (e: kotlinx.coroutines.CancellationException) {
            _runState.value = ChatRunState.Cancelled()
            throw e
        } catch (e: Exception) {
            val code = (e as? com.bettertalker.app.data.llm.ProviderError)?.code
            android.util.Log.e("CopilotLLM", "apply-structure failed " +
                e.javaClass.simpleName + " code=$code")
            val msg = friendlyChatError(e)
            _runState.value = ChatRunState.Error(msg)
            postText(msg)
        } finally {
            _chatBusy.value = false
            if (_runState.value is ChatRunState.Generating) {
                _runState.value = ChatRunState.Success
            }
        }
    }

    /**
     * Confirma a prévia: converte em seções (INTRO/BODY/CONCLUSION) e
     * persiste via `OutlineImportService` (mesmo contrato do `linkDraft`).
     * Sem seções existentes — ou com [replace] — substitui; senão anexa.
     */
    fun applyStructure(replace: Boolean) = viewModelScope.launch {
        val nid = noteId ?: return@launch
        val preview = _structurePreview.value ?: return@launch
        val noteTitle = db.noteDao().get(nid)?.title?.takeIf { it.isNotBlank() } ?: "Discurso"
        try {
            val fresh = com.bettertalker.app.data.export.toOutlineConversion(
                preview.sections, nid, noteTitle,
            )
            val conversion = if (replace || !preview.hasExisting) {
                fresh
            } else {
                val existingSecs = db.speechSectionDao().forNote(nid)
                    .map { it.toDomain() }
                val subMap = existingSecs.associate { s ->
                    s.id to db.subPointDao().forSection(s.id).map { it.toDomain() }
                }
                // T5 (Fase 2.1): corpos com título já existente são pulados —
                // "adicionar ao final" não duplica tópico.
                val pulados = com.bettertalker.app.data.export.countDuplicateBodyTitles(
                    existingSecs, fresh,
                )
                if (pulados > 0) {
                    android.util.Log.i(
                        "CopilotLLM",
                        "apply-structure: $pulados seção(ões) duplicada(s) pulada(s) no adicionar"
                    )
                }
                com.bettertalker.app.data.export.mergeAppend(existingSecs, subMap, fresh)
            }
            outlineImportService.persist(conversion, DiscourseType.S34_DISCOURSE)
            _structurePreview.value = null
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Inserido na nota. Você pode editar livremente.")))
            viewModelScope.launch { refreshReadiness() }
        } catch (_: Exception) {
            post(false, "text", ChatCodec.escMap(mapOf(
                "text" to "Não consegui inserir na nota. Tente de novo.")))
        }
    }

    /** Limpa Result/Error depois de levar o texto ao composer. */
    fun consumeVoiceResult() = speechRecognizer.consume()

    // ---------- T2 (voz): TTS nativo (TextToSpeech, pt-BR) ----------

    private val textToSpeech: com.bettertalker.app.data.voice.VoiceEngine by lazy {
        voiceEngine ?: com.bettertalker.app.data.voice.TextToSpeechManager(app)
    }

    /** TTS pronto (voz pt-BR instalada no aparelho). */
    val ttsReady: StateFlow<Boolean> = textToSpeech.ready

    /** Inicialização do TTS terminou (para o aviso único de voz ausente). */
    val ttsInitialized: StateFlow<Boolean> = textToSpeech.initialized

    /** Leitura em andamento (botão ▶/⏸ do T4). */
    val ttsSpeaking: StateFlow<Boolean> = textToSpeech.speaking

    /** Lê uma resposta em voz alta — sempre o texto PÓS-GATE. */
    fun speakMessage(text: String) {
        // P0 voz: não inicia TTS com o microfone ativo.
        val voice = voiceState.value
        if (voice is com.bettertalker.app.data.voice.VoiceInputState.Listening ||
            voice is com.bettertalker.app.data.voice.VoiceInputState.Processing
        ) return
        textToSpeech.speak(com.bettertalker.app.data.voice.prepareForSpeech(text))
    }

    /** Para a leitura em andamento. */
    fun stopSpeaking() = textToSpeech.stop()

    override fun onCleared() {
        speechRecognizer.destroy()
        // Ownership é do processo (TtsLifecycle); a tela só para a fala.
        textToSpeech.stop()
        super.onCleared()
    }

    class Factory(
        private val ctx: android.content.Context,
        private val db: AppDatabase,
        private val noteId: String? = null,
        private val voiceEngine: com.bettertalker.app.data.voice.VoiceEngine? = null
    ) : ViewModelProvider.Factory {
        @Suppress("UNCHECKED_CAST")
        override fun <T : ViewModel> create(modelClass: Class<T>): T = CopilotViewModel(ctx, db, noteId, voiceEngine) as T
    }
}

/**
 * F20-F1 — candidatos S-34 do turno: anexos citados no texto primeiro (mais
 * específicos), depois os vinculados à nota, sem duplicar. Puro/testável.
 */
fun s34CandidateIds(citedIds: List<String>, linkedIds: List<String>): List<String> =
    (citedIds + linkedIds).distinct()

/**
 * T3 (Bug #7) — comandos de referência são determinísticos: com provider
 * ativo continuam postando o card (📖 No acervo / ⚠️ sem fonte) em vez de
 * serem respondidos pelo modelo. Puro/testável.
 */
fun isRefsCommand(intent: ChatIntent.Intent): Boolean =
    intent is ChatIntent.Intent.OutlineRefs || intent is ChatIntent.Intent.CheckRefs

/** T2 (Bug #10) — normaliza o título do bloco ativo (branco → null). Puro/testável. */
fun normalizeActiveBlockTitle(title: String?): String? =
    title?.trim()?.takeIf { it.isNotBlank() }

/**
 * Monta o [OutlineConversion] a partir do draft para persistir via
 * `OutlineImportService`. Pura, testável sem Context/Room.
 *
 * DÉBITO (3.2.3c):
 * - Erros de conversão são silenciados no caller (try/catch que não
 *   propaga); telemetria futura, se conveniente.
 * - Draft sem seções (`size < 2`) não chega ao converter — herdado do fluxo.
 * - Sync de seções/sub-pontos para a nuvem ainda não existe (roadmap; sync
 *   hoje cobre só nota + OutlineEntity).
 */
internal fun buildOutlineConversion(
    title: String,
    totalMinutes: Int?,
    sections: List<OutlineSection>,
    preamble: String,
    noteId: String,
    discourseType: DiscourseType = DiscourseType.S34_DISCOURSE,
    converter: OutlineConverter = OutlineConverter(),
): OutlineConversion {
    val parsed = ParsedOutline(
        title = title,
        totalMinutes = totalMinutes,
        sections = sections,
        preamble = preamble,
    )
    return converter.convert(parsed, noteId, discourseType)
}

/**
 * Decide se a rota Oratory deve degradar para o chat normal.
 *
 * Motivo: esboços colados/importados que não passam pelo
 * `S34ImportHook` nunca populam `s34_outlines` → `_lastS34Document`
 * fica null → o usuário via "Importe o S-34" mesmo com esboço válido
 * vinculado. Todo o resto do produto (dossiê, `buildContextBlock`,
 * greeting) já é agnóstico ao tipo.
 *
 * #15a: sem S-34 o gate duro foi removido — degrada SEMPRE (com ou sem
 * esboço convertido) e o aviso suave [NO_S34_WARNING] entra no fim da
 * resposta. Com S-34, a geração oratória ancorada segue normal.
 *
 * Pura, testável.
 */
internal fun shouldDegradeOratoryToChat(hasS34Document: Boolean): Boolean = !hasS34Document

/**
 * O aviso de S-34 ausente só faz sentido em nota do tipo S-34. Partes V&M
 * (Tesouros, Ministério, demonstração) nunca terão S-34 vinculado por
 * definição e não devem receber o alerta no fim da resposta.
 */
internal fun needsS34Warning(discourseType: DiscourseType?): Boolean =
    discourseType == DiscourseType.S34_DISCOURSE

/**
 * #15d-escopo: a sugestão de vincular publicações é legítima quando o RAG
 * veio fraco (< MIN_RELEVANT_HITS relevantes), a nota NÃO tem anexos
 * indexados e existe publicação indexada não vinculada — há o que vincular
 * e vincular ajudaria. Pura/testável.
 */
internal fun shouldSuggestScope(
    relevantCount: Int,
    hasNoteAttachments: Boolean,
    hasUnlinkedIndexed: Boolean,
): Boolean = relevantCount < MIN_RELEVANT_HITS && !hasNoteAttachments && hasUnlinkedIndexed

/**
 * Inversão de contexto (correção): a prosa em foco que vai ao LLM.
 *
 * Sempre a prosa do bloco, com ou sem alvo empurrado — o dossiê
 * (metadados) viaja em `contextBlock`, nunca no lugar da prosa.
 * Vazio entra vazio (nunca inventa); nunca zera prosa existente.
 *
 * Pura, testável.
 */
internal fun focusTextForLlm(blockText: String): String = blockText

// ---------- Modo guiado seção-a-seção: navegação pura ----------

/** Direção da navegação entre seções reais do editor. */
enum class GuideNavDirection { NEXT, PREV }

/**
 * Destino decidido para um comando de navegação. Puro/testável.
 */
sealed interface GuideNavTarget {
    /** Troca o escopo para a seção indicada. */
    data class MoveTo(val sectionId: String) : GuideNavTarget
    /** NEXT na última seção. */
    data object NoNext : GuideNavTarget
    /** PREV na primeira (ou sem foco). */
    data object NoPrev : GuideNavTarget
    /** Sem seções na nota. */
    data object NoSections : GuideNavTarget
}

const val GUIDE_NO_NEXT_MESSAGE = "Não há próxima seção."
const val GUIDE_NO_PREV_MESSAGE = "Não há seção anterior."

/** 3.4: foco do próximo turno — Tópico (default) ou Discurso inteiro. */
enum class FocusMode { SECTION, WHOLE }

/** #10c: avisos do escopo Discurso inteiro (escrita/navegação pedem tópico). */
const val FOCUS_WHOLE_INSERT_NOTICE = "Mude o foco para Tópico para inserir no card."
const val FOCUS_WHOLE_NAV_NOTICE = "Mude o foco para Tópico para navegar entre seções."

/**
 * #10c: alvo do retorno WHOLE→SECTION — último foco válido ou 1ª seção da
 * nota; null = sem seções (permanece em WHOLE). Puro/testável.
 */
internal fun focusRestoreTarget(lastFocused: String?, sectionIds: List<String>): String? =
    lastFocused?.takeIf { it in sectionIds } ?: sectionIds.firstOrNull()

/**
 * #10c: aviso quando o escopo WHOLE bloqueia a ação; null = segue normal.
 * Puro/testável.
 */
internal fun focusBlockedNotice(mode: FocusMode, insert: Boolean, nav: Boolean): String? = when {
    mode != FocusMode.WHOLE -> null
    insert -> FOCUS_WHOLE_INSERT_NOTICE
    nav -> FOCUS_WHOLE_NAV_NOTICE
    else -> null
}
const val GUIDE_NO_FOCUS_MESSAGE = "Abra um tópico no editor para navegar entre seções."

/**
 * Decide o destino: NEXT avança (sem gate — #25-fix-c), PREV sempre permite;
 * sem foco, NEXT começa pela primeira. `orderedIds` na ordem do editor.
 * Puro/testável.
 */
internal fun resolveNavTarget(
    orderedIds: List<String>,
    currentId: String?,
    direction: GuideNavDirection,
): GuideNavTarget {
    if (orderedIds.isEmpty()) return GuideNavTarget.NoSections
    val idx = orderedIds.indexOf(currentId)
    return when (direction) {
        GuideNavDirection.NEXT -> {
            if (idx < 0) return GuideNavTarget.MoveTo(orderedIds.first())
            if (idx + 1 >= orderedIds.size) return GuideNavTarget.NoNext
            GuideNavTarget.MoveTo(orderedIds[idx + 1])
        }
        GuideNavDirection.PREV -> {
            if (idx - 1 < 0) return GuideNavTarget.NoPrev
            GuideNavTarget.MoveTo(orderedIds[idx - 1])
        }
    }
}

/** Rótulo legado de navegação; o fio único não posta anúncio de foco. */
internal fun guideAnnounceLabel(index: Int, total: Int, title: String, minutes: Int): String =
    "— Tópico ${index + 1} de $total: $title ($minutes min) —"

private fun normalizeNavText(text: String): String =
    " ${com.bettertalker.app.data.util.normalizeText(text)} "

/** "próximo/próxima/seguinte/avançar" (o `force` se decide à parte). Puro/testável. */
internal fun isNextCommand(text: String): Boolean {
    val t = normalizeNavText(text)
    return listOf("proximo", "proxima", "seguinte", "avancar").any { t.contains(it) }
}

/** "anterior"/"voltar"/"volta". Puro/testável. */
internal fun isPrevCommand(text: String): Boolean {
    val t = normalizeNavText(text)
    return listOf("anterior", "voltar", "volta").any { t.contains(it) }
}

/**
 * "aprovar"/"aprovado"/"ok, aprovado" — mas nunca "desaprovar".
 * Puro/testável.
 */
internal fun isApproveCommand(text: String): Boolean {
    val t = normalizeNavText(text)
    return t.contains("aprov") && !t.contains("desaprov")
}

/**
 * T2 — prioridade unificada do foco: push > seleção > bloco > discurso.
 *
 * O alvo empurrado pelo editor vence os canais legados (que podem apontar
 * para outro tópico ou nada). Sem push, vale a ordem antiga. Pura, testável.
 */
/**
 * #14-fix: campos de foco EFETIVOS do turno — em WHOLE (Discurso inteiro) o
 * bloco ativo e a seleção do editor NÃO valem (o foco é a nota inteira);
 * em SECTION, passam intactos. Puro/testável.
 */
internal fun effectiveFocusFields(
    whole: Boolean,
    activeBlockTitle: String?,
    selection: String,
): Pair<String?, String> = if (whole) null to "" else activeBlockTitle to selection

internal fun pushedFirstFocus(
    pushedTitle: String?,
    selection: String,
    activeBlockTitle: String?,
    noteBody: String,
): String = when {
    !pushedTitle.isNullOrBlank() -> pushedTitle
    selection.isNotEmpty() -> selection
    activeBlockTitle != null -> activeBlockTitle
    else -> noteBody
}

/**
 * T4 — hint estrutural do turno: o tópico empurrado manda sobre o bloco
 * ativo/seleção. Sem push, vale o legado. Pura, testável.
 */
internal fun structuralHint(
    pushedTitle: String?,
    activeBlockTitle: String?,
    selection: String,
): String? = pushedTitle?.takeIf { it.isNotBlank() } ?: activeBlockTitle ?: selection

/**
 * T2 — mensagem visível de falha de import (pura/testável). Usa o texto do
 * [com.bettertalker.app.data.repo.ImportException] quando ele é humano
 * (ex.: formato não suportado); senão, orientação genérica.
 */
internal fun importFailureMessage(e: Throwable): String =
    (e as? com.bettertalker.app.data.repo.ImportException)
        ?.message?.takeIf { it.isNotBlank() }
        ?: "Não consegui importar o esboço. Use JWPUB ou DOCX (PDF como fallback)."

/** T2 — S-34 detectado, mas sem estrutura extraível (parser não achou seções). */
internal const val S34_PARSE_FAILURE_MESSAGE =
    "Detectei um esboço S-34, mas não consegui extrair as seções. Verifique o formato."

/**
 * Aplica as operações nas strings (html autoritativo, md acompanhando).
 * null = âncora não encontrada (stale) — nunca aplica parcial. Puro/testável.
 *
 * O html é decodificado antes do match: o editor persiste acentos como
 * entidades e a âncora (texto puro) nunca bateria no cru (§23).
 */
internal fun applyProposalOps(
    html: String,
    md: String,
    focus: String,
    proposal: CopilotEditProposal
): Pair<String, String>? {
    var h = com.bettertalker.app.data.edit.unescapeHtmlEntities(html)
    var m = md
    for (op in proposal.operations) {
        when (op) {
            is EditOperation.Replace -> {
                if (!h.contains(focus) || !m.contains(focus)) return null
                h = h.replaceFirst(focus, op.contentHtml)
                m = m.replaceFirst(focus, stripHtmlToText(op.contentHtml))
            }
            is EditOperation.Insert -> {
                val anchor = h.indexOf(focus)
                if (anchor < 0 || !m.contains(focus)) return null
                val at = if (op.position ==
                    com.bettertalker.app.data.edit.InsertPosition.BEFORE) anchor
                else anchor + focus.length
                h = h.substring(0, at) + op.contentHtml + h.substring(at)
                val mAnchor = m.indexOf(focus)
                val mAt = if (op.position ==
                    com.bettertalker.app.data.edit.InsertPosition.BEFORE) mAnchor
                else mAnchor + focus.length
                val mdNew = stripHtmlToText(op.contentHtml)
                m = m.substring(0, mAt) + mdNew + m.substring(mAt)
            }
            is EditOperation.Delete -> {
                if (!h.contains(focus) || !m.contains(focus)) return null
                h = h.replaceFirst(focus, "")
                m = m.replaceFirst(focus, "")
            }
        }
    }
    return h to m
}

/**
 * T2 (Bug #14) — bloco textual da seção para o fluxo de proposta: título
 * (âncora do foco) + conteúdo (alvo real; contentHtml cru preserva o HTML).
 * Puro/testável.
 */
internal fun sectionProposalBlock(title: String, contentHtml: String): String =
    if (contentHtml.isBlank()) title else "$title\n\n$contentHtml"

/**
 * #16-fix-b: bloco do foco da oratória. Quando o foco é uma seção, o LLM
 * recebe o bloco REAL (título + contentHtml) — antes ia só o título
 * (`pushedFirstFocus`) e a prosa escrita/editada nunca chegava ao modelo
 * (bug do T8 no teste #16). Sem seção, mantém o foco resolvido. O valor
 * satisfaz a invariante do aceite (`sectionProposalBlock.contains(this)`).
 * Puro/testável.
 */
internal fun oratoryFocusBlock(
    sectionTitle: String?,
    sectionContentHtml: String?,
    fallbackFocus: String,
): String = if (sectionTitle.isNullOrBlank()) {
    fallbackFocus
} else {
    sectionProposalBlock(sectionTitle, sectionContentHtml.orEmpty())
}

// ---------- FALTA-2: proposta de estrutura da seção (pura) ----------

/** Aviso quando a seção mudou depois da proposta (nada é aplicado). */
const val STRUCTURE_STALE_NOTICE = "Proposta obsoleta — o texto mudou desde que foi gerada."

/** Aviso quando a proposta é rejeitada (nada é escrito). */
const val STRUCTURE_REJECTED_NOTICE = "Proposta rejeitada — nada foi alterado."

/** 1C.2.1B1: aceite concluído — a decisão já foi persistida na transação. */
const val STRUCTURE_APPLIED_NOTICE = "Estrutura aplicada."

/** 1C.2.1B1: proposta inválida — nada aplicado nem memorizado. */
const val STRUCTURE_INVALID_NOTICE = "A estrutura ficou inválida. Gere novamente."

/** 1C.2.1B1: falha ao aplicar/persistir — nada foi memorizado. */
const val STRUCTURE_APPLY_FAILED_NOTICE =
    "Não consegui aplicar a estrutura. Tente novamente."

/**
 * 1C.2.1B1: a decisão JÁ foi registrada no Room; apenas o campo legado
 * `agreedApproach` não coube no teto de 500 chars. O aviso nunca deve dizer
 * que a decisão não foi memorizada — só que o campo legado foi preservado.
 */
const val STRUCTURE_APPROACH_NOT_STORED_NOTICE =
    "Estrutura aplicada e decisão registrada. A abordagem não pôde ser " +
        "atualizada no campo legado de abordagem (limite de 500 caracteres); " +
        "o texto anterior foi preservado."

/**
 * 1C.2.0/1C.2.1B1: a decisão já está persistida. [NoSpace] diferencia apenas
 * a impossibilidade de atualizar o campo legado `agreedApproach`.
 */
internal fun structureAppliedNotice(
    write: com.bettertalker.app.data.copilot.ConfirmedApproachWrite,
): String = if (write is com.bettertalker.app.data.copilot.ConfirmedApproachWrite.NoSpace) {
    STRUCTURE_APPROACH_NOT_STORED_NOTICE
} else {
    STRUCTURE_APPLIED_NOTICE
}

/** Erro quando o foco não é uma seção (sub-ponto ou chat genérico). */
const val STRUCTURE_NEEDS_SECTION_MESSAGE =
    "Para propor estrutura, foque numa seção (não num sub-ponto)."

/**
 * Erro de alvo para `proposeStructureFor`: null = foco válido em seção.
 * Puro/testável.
 */
internal fun structureTargetError(target: DraftTarget?): String? =
    if (target is DraftTarget.Section) null else STRUCTURE_NEEDS_SECTION_MESSAGE

/**
 * Aceite da proposta de estrutura: MESMA regra relaxada usada na criação
 * (#8f/paridade). A flag vem da UI da proposta — nunca reavaliar do zero.
 * Puro/testável.
 */
internal fun validateStructureAccept(
    proposal: com.bettertalker.app.domain.planning.OutlineProposal,
    allowEmptyRefs: Boolean,
): Boolean = com.bettertalker.app.domain.planning.OutlineProposalValidator
    .validate(proposal, allowEmptyRefs = allowEmptyRefs) is
    com.bettertalker.app.domain.planning.ValidationResult.Valid

/** Overload para a proposta de seção (flag embutida na UI). */
internal fun validateStructureAccept(ui: CopilotViewModel.StructureProposalUi): Boolean =
    validateStructureAccept(ui.proposal, ui.allowEmptyRefs)

/**
 * Falha do validador em `proposeStructureFor`: com refs no request é drift
 * do LLM (retry ajuda); sem refs é determinístico — orienta em vez de mentir.
 * Puro/testável.
 */
internal fun structureFailureMessage(hasRefs: Boolean): String =
    if (hasRefs) {
        "A estrutura veio incompleta. Tente novamente."
    } else {
        "A seção não tem referências bíblicas; a estrutura veio sem refs. " +
            "Adicione refs ou revise manualmente."
    }

/**
 * Monta o pedido de estrutura a partir da seção em foco (+ princípios do
 * dossiê, se houver). Escopo por seção: `totalMinutes` = minutos da
 * própria seção; as refs da seção viram o conjunto autorizado (o prompt
 * e o parser exigem subconjunto — nada inventado). Puro/testável.
 */
internal fun buildStructureRequest(
    section: SpeechSection,
    methodPrinciples: List<String> = emptyList(),
    id: String = newId("sgen"),
    subPoints: List<SubPoint> = emptyList(),
): OutlineGenerationRequest {
    // E2E (device): no nível da seção, as refs do esboço vivem nos
    // SUB-PONTOS — agregar (ordem de aparição, trim, dedupe), MESMO padrão
    // do DossierBuilder. Sem isto o validador barra a proposta do #3c
    // ("A estrutura veio incompleta") em qualquer seção criada pelo app.
    val subs = subPoints.sortedBy { it.order }
    val bible = (section.bibleRefs + subs.flatMap { it.bibleRefs })
        .map { it.trim() }
        .filter { it.isNotBlank() }
        .distinct()
    val pubs = (section.publicationRefs + subs.flatMap { it.publicationRefs })
        .filter { it.symbol.isNotBlank() }
        .distinct()
    return OutlineGenerationRequest(
        id = id,
        theme = section.title,
        totalMinutes = section.minutes,
        audience = Audience.GENERAL,
        angle = OutlineAngle.PRACTICAL,
        bibleRefs = bible,
        publicationRefs = pubs,
        methodPrinciples = methodPrinciples,
        sectionScoped = true,
    )
}

/**
 * Escolhe o plano da seção focada dentro da proposta: melhor casamento de
 * título (normalizado, contém) e, sem casamento, o primeiro. Null = sem
 * seções (proposta vazia — o validador já barraria). Puro/testável.
 */
internal fun pickSectionPlan(proposal: OutlineProposal, sectionTitle: String): SectionPlan? {
    if (proposal.sections.isEmpty()) return null
    val want = sectionTitle.trim().lowercase()
    return proposal.sections.firstOrNull {
        it.title.trim().lowercase().isNotBlank() &&
            (it.title.trim().lowercase().contains(want) || want.contains(it.title.trim().lowercase()))
    } ?: proposal.sections.first()
}

/**
 * Aplica o plano aprovado na seção: objetivo (= ideia central), minutos e
 * refs (merge com dedupe); abordagem confirmada é acrescentada em linha
 * completa, ou fica intacta se não houver espaço. `approvedAt` e o resto
 * passam intactos — aprovação é passo separado (#3a).
 * Puro/testável.
 */
internal fun applyStructurePlan(
    section: SpeechSection,
    plan: SectionPlan,
    summary: String,
    now: Long = System.currentTimeMillis(),
): SpeechSection = applyStructurePlanResult(section, plan, summary, now).section

/**
 * 1C.2.0: além da seção resultante, devolve o resultado EXPLÍCITO da
 * memorização da abordagem. O chamador não pode anunciar “memorizado” quando
 * o teto de 500 chars impediu a escrita.
 */
internal data class StructurePlanApplication(
    val section: SpeechSection,
    val approachWrite: com.bettertalker.app.data.copilot.ConfirmedApproachWrite,
)

internal fun applyStructurePlanResult(
    section: SpeechSection,
    plan: SectionPlan,
    summary: String,
    now: Long = System.currentTimeMillis(),
): StructurePlanApplication {
    val bible = (section.bibleRefs + plan.bibleRefs).distinct()
    val pubs = (section.publicationRefs + plan.publicationRefs).distinct()
    val current = section.agreedApproach
    // 1C.2.0: este é um aceite EXPLÍCITO do usuário; a linha nova recebe o
    // marcador de confirmação. Linhas legadas permanecem intactas e não são
    // convertidas automaticamente.
    val write = com.bettertalker.app.data.copilot.mergeConfirmedApproachText(current, summary)
    val approach = when (write) {
        is com.bettertalker.app.data.copilot.ConfirmedApproachWrite.Stored -> write.text
        else -> current?.takeIf { it.isNotBlank() }
    }
    return StructurePlanApplication(
        section = section.copy(
            objective = plan.mainIdea,
            minutes = plan.minutes,
            bibleRefs = bible,
            publicationRefs = pubs,
            agreedApproach = approach,
            updatedAt = now,
        ),
        approachWrite = write,
    )
}

/** Decisão do aceite: aplica ou barra por stale. Puro/testável. */
sealed interface StructureAcceptDecision {
    data class Apply(
        val updated: SpeechSection,
        val approachWrite: com.bettertalker.app.data.copilot.ConfirmedApproachWrite,
    ) : StructureAcceptDecision
    data object Stale : StructureAcceptDecision
}

/**
 * Decide o aceite: hash da seção atual vs. hash da criação. Revalidação
 * do `proposal` acontece no chamador (precisa do validate).
 * Puro/testável.
 */
internal fun decideStructureAccept(
    current: SpeechSection,
    sectionBaseHash: String,
    plan: SectionPlan,
    summary: String,
    now: Long = System.currentTimeMillis(),
): StructureAcceptDecision {
    if (hashText(sectionProposalBlock(current.title, current.contentHtml)) != sectionBaseHash) {
        return StructureAcceptDecision.Stale
    }
    val application = applyStructurePlanResult(current, plan, summary, now)
    return StructureAcceptDecision.Apply(application.section, application.approachWrite)
}

// ---------- F5b (Modo C): estruturar texto colado de publicação (pura) ----------

/** Foco inválido (sub-ponto ou nada): orienta a focar uma seção. */
const val STRUCTURE_PASTED_NEEDS_SECTION_MESSAGE =
    "Foque numa seção com o texto colado para estruturar."

/** Seção em foco sem texto colado (o comando confirma; o conteúdo não existe). */
const val STRUCTURE_PASTED_EMPTY_MESSAGE =
    "Cole o texto de uma publicação numa seção e foque nela antes de pedir."

/** Duração total default do esboço estruturado (o usuário ajusta depois). */
const val STRUCTURE_PASTED_TOTAL_MINUTES = 30

/** Aviso quando a nota mudou depois da proposta (nada é aplicado). */
const val NOTE_STRUCTURE_STALE_NOTICE = "Proposta obsoleta — o texto da nota mudou."

/** Aviso quando a proposta é rejeitada (nada é escrito). */
const val NOTE_STRUCTURE_REJECTED_NOTICE = "Proposta rejeitada — nada foi alterado."

const val NOTE_STRUCTURE_INVALID_NOTICE = "A estrutura ficou inválida. Gere novamente."

const val NOTE_STRUCTURE_FAILED_NOTICE = "Não consegui aplicar a estrutura. Tente novamente."

/** Erro de conteúdo vazio para o comando: null = há texto. Puro/testável. */
internal fun structurePastedEmptyError(sourceText: String): String? =
    if (sourceText.isBlank()) STRUCTURE_PASTED_EMPTY_MESSAGE else null

/** Erro de alvo para `structureFromPasted`: null = foco válido em seção. Puro. */
internal fun structurePastedTargetError(target: DraftTarget?): String? =
    if (target is DraftTarget.Section) null else STRUCTURE_PASTED_NEEDS_SECTION_MESSAGE

/** F5c: aviso de aceite com a contagem REAL de seções persistidas. Puro. */
internal fun structureAppliedNotice(totalSections: Int): String =
    "Estrutura aplicada. $totalSections seções criadas."

/**
 * F5c: o dossiê deve repetir a ORIENTAÇÃO DO ORADOR? Não quando o bloco
 * estrutural do S-34 já a carrega (a mesma instrução não aparece em dois
 * blocos do mesmo prompt). Sem bloco estrutural — ou sem nota — o dossiê
 * mantém a orientação. Puro/testável.
 */
internal fun dossierSpeakerNoteIncluded(structural: OutlineStructureContext?): Boolean =
    structural?.speakerNote.isNullOrBlank()

// ---------- F5d (Modo B): ângulos para um discurso do zero (pura) ----------

/** Duração total default dos ângulos (o usuário ajusta na aplicação). */
const val ANGLES_TOTAL_MINUTES = 30

/** Pedido sem tema: o chat pergunta o tema em vez de gerar às cegas. */
const val ANGLES_NEEDS_THEME_MESSAGE =
    "Sobre qual tema? Diga 'me dá opções para um discurso sobre <tema>'."

/** Propositor sem nenhuma proposta válida (LLM/retrieval). */
const val ANGLES_EMPTY_MESSAGE =
    "Não consegui gerar ângulos para este tema. Tente reformular."

const val MULTI_PROPOSAL_INVALID_NOTICE = "Essa opção ficou inválida. Gere novamente."

const val MULTI_PROPOSAL_NEEDS_NOTE_NOTICE =
    "Abra uma nota para escolher e aplicar uma estrutura."

/** Resultado do pedido de ângulos: UI pronta ou erro para o chat. */
sealed interface AnglesOutcome {
    data class Ui(val ui: CopilotViewModel.MultiProposalUi) : AnglesOutcome
    data class Error(val message: String) : AnglesOutcome
}

/**
 * F5d: decide o resultado do propose() — tema ausente ou 0 válidas viram
 * mensagem no chat; caso contrário, `MultiProposalUi` pendente.
 * Puro/testável.
 */
internal fun buildAnglesOutcome(
    theme: String?,
    proposals: List<OutlineProposal>,
    id: String = newId("mprop"),
): AnglesOutcome {
    val clean = theme?.trim().orEmpty()
    if (clean.isBlank()) return AnglesOutcome.Error(ANGLES_NEEDS_THEME_MESSAGE)
    if (proposals.isEmpty()) return AnglesOutcome.Error(ANGLES_EMPTY_MESSAGE)
    return AnglesOutcome.Ui(
        CopilotViewModel.MultiProposalUi(id = id, theme = clean, proposals = proposals),
    )
}

/**
 * F5d: converte a escolha do card em `NoteStructureProposalUi` — MESMO
 * contrato/aceite do #5b (nada de lógica duplicada). Null = id inexistente.
 * Puro/testável.
 */
internal fun noteStructureProposalFromChoice(
    ui: CopilotViewModel.MultiProposalUi,
    proposalId: String,
    noteId: String,
    currentSectionCount: Int,
    noteBaseHash: String,
    id: String = newId("nsp"),
): CopilotViewModel.NoteStructureProposalUi? {
    val proposal = ui.proposals.firstOrNull { it.id == proposalId } ?: return null
    return CopilotViewModel.NoteStructureProposalUi(
        id = id,
        noteId = noteId,
        title = proposal.title,
        summary = proposal.summary,
        totalMinutes = proposal.totalMinutes,
        sections = proposal.sections,
        hints = listOf("opção escolhida (${proposal.angle})"),
        currentSectionCount = currentSectionCount,
        noteBaseHash = noteBaseHash,
    )
}

/**
 * F5b: monta o pedido de estruturação do texto colado. Refs bíblicas e de
 * publicação são EXTRAÍDAS do próprio conteúdo (mesmo formato canônico do
 * `OutlineConverter`) — o conjunto autorizado não inventa nada. O tema é o
 * título atual da seção (o LLM deriva o título real do conteúdo).
 * Puro/testável.
 */
internal fun buildStructureFromPastedRequest(
    section: SpeechSection,
    sourceContent: String,
    id: String = newId("sgen"),
    // #8b: hint V&M ("TALK:10min") — natureza + duração no prompt.
    materialNature: String? = null,
): OutlineGenerationRequest {
    val bible = RefDetector.detectBible(sourceContent).map {
        val abbrev = normalizeBibleBookName(it.label) ?: it.label
        "$abbrev ${it.chapter}:${it.verse}"
    }.distinct()
    val pubs = RefDetector.detect(sourceContent).map {
        PublicationRef(
            symbol = canonicalPublicationSymbol(it.pubKey, it.editionKey),
            page = it.page,
            paragraph = it.paragraph,
            article = it.article,
            chapter = it.chapter,
        )
    }.distinct()
    return OutlineGenerationRequest(
        id = id,
        theme = section.title,
        // #8b: material V&M tem duração própria (o hint manda no prompt).
        totalMinutes = materialMinutesOf(materialNature) ?: STRUCTURE_PASTED_TOTAL_MINUTES,
        audience = Audience.GENERAL,
        angle = OutlineAngle.PRACTICAL,
        bibleRefs = bible,
        publicationRefs = pubs,
        methodPrinciples = emptyList(),
        sourceContent = sourceContent,
        materialNature = materialNature,
    )
}

/** F5b: hash da nota inteira (título + seções) para o gate de stale. Puro. */
internal fun noteStructureHash(noteTitle: String?, sections: List<SpeechSection>): String =
    hashText(
        noteTitle.orEmpty().trim() + "\n" +
            sections.joinToString("\n\n") { sectionProposalBlock(it.title, it.contentHtml) },
    )

/** F5b: reconstrói a proposta completa a partir da UI (validar/converter). Puro. */
internal fun noteProposalOf(ui: CopilotViewModel.NoteStructureProposalUi): OutlineProposal =
    OutlineProposal(
        id = ui.id,
        angle = OutlineAngle.PRACTICAL,
        audience = Audience.GENERAL,
        title = ui.title,
        summary = ui.summary,
        totalMinutes = ui.totalMinutes,
        sections = ui.sections,
    )

/**
 * F5b: corpo de 1 seção do plano — vira sub-pontos/refs no converter
 * (mesma mecânica do esboço importado). Puro/testável.
 */
internal fun sectionPlanBody(plan: SectionPlan): String = buildString {
    if (plan.mainIdea.isNotBlank()) append(plan.mainIdea.trim())
    plan.bibleRefs.forEach {
        if (isNotEmpty()) append('\n')
        append("[Leia $it.]")
    }
    plan.publicationRefs.forEach { r ->
        if (isNotEmpty()) append('\n')
        append("(${r.symbol}${r.page?.let { p -> " p. $p" } ?: ""})")
    }
}

/**
 * F5b: converte a proposta de NOTA em [OutlineConversion] reusando
 * [buildOutlineConversion] (converter existente: intro/conclusão
 * sintetizadas no caminho S-34; sub-pontos extraídos do corpo).
 * Puro/testável.
 */
internal fun proposalToConversion(
    proposal: OutlineProposal,
    noteId: String,
    converter: OutlineConverter = OutlineConverter(),
): OutlineConversion {
    val sections = proposal.sections.mapIndexed { i, plan ->
        OutlineSection(
            title = plan.title,
            minutes = plan.minutes,
            order = i,
            body = sectionPlanBody(plan),
        )
    }
    return buildOutlineConversion(
        title = proposal.title,
        totalMinutes = proposal.totalMinutes,
        sections = sections,
        preamble = "",
        noteId = noteId,
        converter = converter,
    )
}

/** Decisão do aceite da proposta de nota: aplica, invalida ou barra por stale. */
sealed interface NoteStructureAcceptDecision {
    data class Apply(val conversion: OutlineConversion) : NoteStructureAcceptDecision
    data object Stale : NoteStructureAcceptDecision
    data object Invalid : NoteStructureAcceptDecision
}

/**
 * F5b: decide o aceite — revalida a proposta e compara o hash atual da nota
 * com o da criação. Só [NoteStructureAcceptDecision.Apply] escreve (via
 * `persist` no chamador). Puro/testável.
 */
internal fun decideNoteStructureAccept(
    ui: CopilotViewModel.NoteStructureProposalUi,
    currentHash: String,
    converter: OutlineConverter = OutlineConverter(),
): NoteStructureAcceptDecision {
    val proposal = noteProposalOf(ui)
    if (!validateStructureAccept(proposal, ui.allowEmptyRefs)) {
        return NoteStructureAcceptDecision.Invalid
    }
    if (currentHash != ui.noteBaseHash) return NoteStructureAcceptDecision.Stale
    return NoteStructureAcceptDecision.Apply(proposalToConversion(proposal, ui.noteId, converter))
}

/**
 * T2 (Bug #14) — aplica a proposta ao bloco da seção e devolve o NOVO
 * conteúdo (sem a linha do título). null = âncora ausente (stale). Puro/testável.
 */
internal fun applyProposalToSectionBlock(
    title: String,
    contentHtml: String,
    focus: String,
    proposal: CopilotEditProposal
): String? {
    val block = sectionProposalBlock(title, contentHtml)
    if (!block.contains(focus)) return null
    val applied = applyProposalOps(block, block, focus, proposal) ?: return null
    // #16-fix-c: o texto aceito não carrega marcadores internos
    // (〈sugestão〉/〈decisão〉): o conteúdo fica, os marcadores saem —
    // preservando o HTML (stripPromptTags genérico comeria os <p>).
    return stripInternalTags(applied.first.removePrefix(title).trimStart('\n', ' ', '\t'))
}

/**
 * #26-fix — trecho (HTML) que o botão primário ADICIONA à seção: o conteúdo
 * proposto pelas ops. O resultado completo (`renderAfterText`/
 * `applyProposalToSectionBlock`) já inclui o texto antigo nos Insert e
 * DUPLICARIA no append; aqui é só o delta. Delete-only → vazio. Puro/testável.
 */
internal fun proposedAdditionContent(proposal: CopilotEditProposal): String =
    proposal.operations.mapNotNull { op ->
        when (op) {
            is EditOperation.Insert -> op.contentHtml
            is EditOperation.Replace -> op.contentHtml
            is EditOperation.Delete -> null
        }
    }.joinToString("\n").trim()

/**
 * #26-fix — conteúdo final da seção no aceite: seção vazia → proposto;
 * com conteúdo + botão padrão → antigo + "\n\n" + proposto (append, NÃO
 * substitui); `forceReplace` (⋯ "Substituir a seção") → resultado completo
 * das operações (comportamento clássico). Proposto vazio (delete-only) →
 * completo. Puro/testável.
 */
internal fun proposalApplyContent(
    oldContentHtml: String,
    proposedContentHtml: String,
    fullContentHtml: String,
    forceReplace: Boolean,
): String = when {
    forceReplace -> fullContentHtml
    proposedContentHtml.isBlank() -> fullContentHtml
    oldContentHtml.isBlank() -> proposedContentHtml
    else -> oldContentHtml.trimEnd() + "\n\n" + proposedContentHtml
}

/** #26-fix: rótulo do botão primário (vazia = usar; com conteúdo = adicionar). Puro/testável. */
internal fun proposalButtonLabel(sectionContentHtml: String): String =
    if (sectionContentHtml.isBlank()) "Usar este texto" else "Adicionar ao final"

/**
 * #26-fix: estado do card após o aceite — marca `applied` SEM tocar no
 * `notice` (o aviso de fidelidade, ex.: "removi uma frase…", permanece
 * visível depois de aplicar). Puro/testável.
 */
internal fun appliedProposalUi(ui: CopilotViewModel.ProposalUi): CopilotViewModel.ProposalUi =
    ui.copy(applied = true)

/**
 * Parse puro de uma mensagem `kind="diagnosis"` em [CopilotViewModel.ChatItem].
 * Payload corrompido vira `kind="text"` com o resumo, sem crash.
 */
internal fun diagnosisChatItem(
    id: String,
    fromMe: Boolean,
    payload: String,
    sectionId: String? = null,
    origin: MessageOrigin = MessageOrigin.LOCAL,
    createdAt: Long = 0L,
): CopilotViewModel.ChatItem {
    val report = diagnosisFromPayload(payload)
    val map = ChatCodec.unescMap(payload)
    return CopilotViewModel.ChatItem(
        id = id,
        fromMe = fromMe,
        kind = if (report == null) "text" else "diagnosis",
        text = map["text"].orEmpty().ifBlank {
            if (report == null) "Diagnóstico indisponível. Reanalise o esboço." else ""
        },
        sectionId = sectionId,
        diagnosis = report,
        origin = origin,
        createdAt = createdAt,
    )
}

/** IDs dos diagnósticos ativos que serão desativados ao reanalisar. */
internal fun diagnosisMessageIdsToDeactivate(items: List<ChatEntity>): List<String> =
    items.filter { it.kind == "diagnosis" }.map { it.id }

/**
 * Parse puro de uma mensagem `kind="coaching"` em [CopilotViewModel.ChatItem].
 * Payload corrompido vira `kind="text"` com o resumo, sem crash.
 */
internal fun pointCoachingChatItem(
    id: String,
    fromMe: Boolean,
    payload: String,
    sectionId: String? = null,
    origin: MessageOrigin = MessageOrigin.LOCAL,
    createdAt: Long = 0L,
): CopilotViewModel.ChatItem {
    val report = pointCoachingFromPayload(payload)
    val map = ChatCodec.unescMap(payload)
    return CopilotViewModel.ChatItem(
        id = id,
        fromMe = fromMe,
        kind = if (report == null) "text" else "coaching",
        text = map["text"].orEmpty().ifBlank {
            if (report == null) "Mentoria indisponível. Reanalise o ponto." else ""
        },
        sectionId = sectionId,
        coaching = report,
        origin = origin,
        createdAt = createdAt,
    )
}

/** IDs dos coachings ativos que serão desativados ao reanalisar. */
internal fun coachingMessageIdsToDeactivate(items: List<ChatEntity>): List<String> =
    items.filter { it.kind == "coaching" }.map { it.id }

/**
 * Parse puro de uma mensagem `kind="review"` em [CopilotViewModel.ChatItem].
 * Payload corrompido vira `kind="text"` com o resumo, sem crash.
 */
internal fun pointReviewChatItem(
    id: String,
    fromMe: Boolean,
    payload: String,
    sectionId: String? = null,
    origin: MessageOrigin = MessageOrigin.LOCAL,
    createdAt: Long = 0L,
): CopilotViewModel.ChatItem {
    val report = pointReviewFromPayload(payload)
    val map = ChatCodec.unescMap(payload)
    return CopilotViewModel.ChatItem(
        id = id,
        fromMe = fromMe,
        kind = if (report == null) "text" else "review",
        text = map["text"].orEmpty().ifBlank {
            if (report == null) "Revisão indisponível. Reanalise o ponto." else ""
        },
        sectionId = sectionId,
        review = report,
        origin = origin,
        createdAt = createdAt,
    )
}

/** IDs das revisões ativas que serão desativadas ao reanalisar. */
internal fun reviewMessageIdsToDeactivate(items: List<ChatEntity>): List<String> =
    items.filter { it.kind == "review" }.map { it.id }

