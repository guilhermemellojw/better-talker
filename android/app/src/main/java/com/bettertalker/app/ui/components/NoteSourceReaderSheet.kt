package com.bettertalker.app.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.bettertalker.app.data.planning.SourceReaderContent
import com.bettertalker.app.data.planning.SourceReaderStatus
import com.bettertalker.app.data.util.NoteSource

/** Rótulo curto e honesto do estado documental exibido no leitor. */
internal fun sourceReaderStatusLabel(content: SourceReaderContent): String = when {
    content.status == SourceReaderStatus.PARTIAL || content.truncated -> "Fonte parcial"
    content.status in setOf(
        SourceReaderStatus.MISSING,
        SourceReaderStatus.INDEXING,
        SourceReaderStatus.TEXT_NOT_FOUND,
    ) -> "Fonte indisponível"

    content.status == SourceReaderStatus.READY -> "Fonte completa"
    else -> "Fonte não verificada"
}

/** Ação primária do leitor, com nomenclatura consistente. */
internal fun sourceReaderActionLabel(): String = "Consultar fonte"

/** TRUST: interpretação não é texto documental da fonte. */
internal const val SOURCE_READER_INTERPRETATION_LABEL =
    "Interpretação — não é o texto da fonte"

/** Estado do reader aberto a partir do sheet de fontes da nota/S-34. */
sealed interface NoteSourceReaderState {
    val source: NoteSource

    data class Loading(override val source: NoteSource) : NoteSourceReaderState
    data class Content(
        override val source: NoteSource,
        val content: SourceReaderContent,
    ) : NoteSourceReaderState

    data class Error(
        override val source: NoteSource,
        val message: String,
    ) : NoteSourceReaderState
}

/**
 * 6.0a/P0 — reader da fonte citada.
 *
 * Mostra o trecho que o prompt usou e o TEXTO COMPLETO da referência no
 * índice. Miss/indexação/texto não encontrado explicam o motivo e oferecem
 * "Abrir Biblioteca"; nunca abrem um trecho aleatório.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NoteSourceReaderSheet(
    state: NoteSourceReaderState,
    onDismiss: () -> Unit,
    onOpenLibrary: () -> Unit,
    referenceLabel: String? = null,
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheetState) {
        Column(
            Modifier
                .fillMaxWidth()
                .fillMaxHeight(0.9f)
                .padding(horizontal = 20.dp)
                .padding(bottom = 24.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "Fonte citada",
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.weight(1f).semantics { heading() },
                )
                IconButton(onClick = onDismiss) {
                    Icon(Icons.Default.Close, "Fechar fonte")
                }
            }

            when (state) {
                is NoteSourceReaderState.Loading -> {
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .height(140.dp)
                            .semantics { liveRegion = LiveRegionMode.Polite },
                        horizontalArrangement = Arrangement.Center,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        CircularProgressIndicator()
                        Spacer(Modifier.padding(horizontal = 6.dp))
                        Text(
                            referenceLabel?.takeIf { it.isNotBlank() }
                                ?.let { "Abrindo fonte: $it…" }
                                ?: "Abrindo fonte…",
                        )
                    }
                }

                is NoteSourceReaderState.Error -> {
                    Text(
                        state.message,
                        color = MaterialTheme.colorScheme.error,
                        modifier = Modifier
                            .padding(vertical = 8.dp)
                            .semantics { liveRegion = LiveRegionMode.Assertive },
                    )
                    TextButton(onClick = onOpenLibrary) { Text(sourceReaderActionLabel()) }
                }

                is NoteSourceReaderState.Content -> {
                    ReaderContent(
                        content = state.content,
                        onOpenLibrary = onOpenLibrary,
                        modifier = Modifier.weight(1f),
                    )
                }
            }
            TextButton(onClick = onDismiss, modifier = Modifier.padding(top = 8.dp)) {
                Text("Voltar à conversa")
            }
        }
    }
}

@Composable
private fun ReaderContent(
    content: SourceReaderContent,
    onOpenLibrary: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier.verticalScroll(rememberScrollState()),
    ) {
        Text(
            content.publicationTitle,
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.SemiBold,
        )
        Text(
            sourceReaderStatusLabel(content),
            style = MaterialTheme.typography.labelLarge,
            fontWeight = FontWeight.SemiBold,
            color = if (content.status == SourceReaderStatus.READY && !content.truncated) {
                MaterialTheme.colorScheme.tertiary
            } else {
                MaterialTheme.colorScheme.onSurfaceVariant
            },
            modifier = Modifier.semantics {
                heading()
                liveRegion = LiveRegionMode.Polite
            },
        )
        if (content.referenceLabel.isNotBlank()) {
            Text(
                content.referenceLabel,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.secondary,
            )
        }
        if (content.locationLabel.isNotBlank()) {
            Text(
                content.locationLabel,
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        content.interpretation?.takeIf { it.isNotBlank() }?.let {
            Text(
                SOURCE_READER_INTERPRETATION_LABEL,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 8.dp),
            )
            Text(
                it,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 4.dp),
            )
        }

        val unavailable = content.status in setOf(
            SourceReaderStatus.MISSING,
            SourceReaderStatus.INDEXING,
            SourceReaderStatus.TEXT_NOT_FOUND,
        )
        if (unavailable) {
            Text(
                content.reason ?: "Fonte indisponível neste aparelho.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(top = 10.dp),
            )
            TextButton(onClick = onOpenLibrary) { Text(sourceReaderActionLabel()) }
        }

        if (content.status == SourceReaderStatus.PARTIAL) {
            Spacer(Modifier.height(10.dp))
            Text(
                "Referência localizada parcialmente",
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.SemiBold,
                color = MaterialTheme.colorScheme.tertiary,
            )
            Text(
                content.reason ?: "Foi possível recuperar este trecho, mas a localização " +
                    "não foi confirmada de forma completa. Confira a edição na Biblioteca.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 4.dp),
            )
        }

        if (content.usedText != null) {
            Spacer(Modifier.height(14.dp))
            Text(
                "Trecho usado na resposta",
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.SemiBold,
            )
            SelectionContainer {
                Text(
                    content.usedText,
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(top = 4.dp),
                )
            }
            if (content.body.length > content.usedText.length) {
                Text(
                    "O Copilot viu ${content.usedText.length} de " +
                        "${content.body.length} caracteres.",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.tertiary,
                    modifier = Modifier.padding(top = 4.dp),
                )
            }
        }

        if (content.body.isNotBlank()) {
            Spacer(Modifier.height(14.dp))
            Text(
                if (content.status == SourceReaderStatus.PARTIAL || content.truncated) {
                    "Texto recuperado da referência"
                } else {
                    "Texto completo da referência"
                },
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.SemiBold,
            )
            SelectionContainer {
                Text(
                    content.body,
                    style = MaterialTheme.typography.bodyLarge,
                    modifier = Modifier.padding(top = 6.dp),
                )
            }
        }

        if (content.truncated) {
            Spacer(Modifier.height(10.dp))
            Text(
                "Conteúdo incompleto",
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.SemiBold,
                color = MaterialTheme.colorScheme.tertiary,
            )
            Text(
                "A recuperação foi limitada. Este trecho não representa a unidade " +
                    "integral; consulte a edição completa na Biblioteca.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 4.dp),
            )
        }
        Spacer(Modifier.height(10.dp))
    }
}
