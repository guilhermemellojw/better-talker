package com.bettertalker.app.ui.hub

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

/**
 * Cartão do esboço atual nas abas Treino/Palco.
 *
 * Mostra tipo/duração/seções, um status curto (prontidão) e a ação principal
 * do modo. "Trocar esboço" fica como ação secundária.
 */
@Composable
internal fun HubCurrentNoteCard(
    title: String,
    badge: String,
    minutes: Int?,
    sectionsCount: Int,
    status: String,
    statusOk: Boolean,
    detail: String?,
    primaryLabel: String,
    onPrimary: () -> Unit,
    secondaryLabel: String,
    onSecondary: () -> Unit,
    tertiaryLabel: String? = null,
    onTertiary: (() -> Unit)? = null,
    /** Palco: lápis de 48dp para editar o mapa mental. */
    onEditMap: (() -> Unit)? = null,
) {
    Card(
        modifier = Modifier.fillMaxWidth().padding(20.dp),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceVariant,
        ),
    ) {
        Column(Modifier.padding(20.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    title,
                    style = MaterialTheme.typography.headlineSmall,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                if (onEditMap != null) {
                    IconButton(onClick = onEditMap) {
                        Icon(
                            Icons.Default.Edit,
                            contentDescription = "Editar mapa mental",
                            modifier = Modifier.height(24.dp),
                        )
                    }
                }
            }
            Spacer(Modifier.height(4.dp))
            Text(
                buildString {
                    append(badge)
                    minutes?.let { append(" · $it min") }
                    if (sectionsCount > 0) {
                        append(" · $sectionsCount ")
                        append(if (sectionsCount == 1) "seção" else "seções")
                    }
                },
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(12.dp))
            Text(
                status,
                style = MaterialTheme.typography.titleSmall,
                color = if (statusOk) {
                    MaterialTheme.colorScheme.secondary
                } else {
                    MaterialTheme.colorScheme.tertiary
                },
                fontWeight = FontWeight.SemiBold,
            )
            detail?.takeIf { it.isNotBlank() }?.let {
                Spacer(Modifier.height(2.dp))
                Text(
                    it,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Spacer(Modifier.height(16.dp))
            // P35-D1/P36-A: em paisagem, a `Column` (altura limitada) repassa
            // ao `Row` das ações um `maxHeight` menor que a altura natural dos
            // botões; sem teto, o `Text` interno de `Button`/`OutlinedButton`
            // é comprimido verticalmente e os rótulos `Apresentar` /
            // `Trocar esboço` ficam cortados (permanecem na árvore semântica).
            // Medir o conteúdo sem esse teto (`unbounded`) preserva rótulo
            // completo, alvo de toque (≥48dp), ausência de sobreposição, o
            // layout vertical (portrait) e escalas de fonte razoáveis, nas
            // duas paletas. Apenas medida da linha de ações; sem redesign.
            Row(
                modifier = Modifier.wrapContentHeight(unbounded = true),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Button(onClick = onPrimary) { Text(primaryLabel) }
                OutlinedButton(onClick = onSecondary) { Text(secondaryLabel) }
            }
            if (tertiaryLabel != null && onTertiary != null) {
                TextButton(onClick = onTertiary) { Text(tertiaryLabel) }
            }
        }
    }
}

/** Empty state das abas Treino/Palco (sem seleção ou sem esboços). */
@Composable
internal fun HubEmptyState(
    text: String,
    actionLabel: String,
    onAction: () -> Unit,
    secondaryLabel: String? = null,
    onSecondary: (() -> Unit)? = null,
) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            modifier = Modifier.padding(horizontal = 32.dp),
        ) {
            Text(
                text,
                style = MaterialTheme.typography.bodyLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(bottom = 16.dp),
            )
            Button(onClick = onAction) {
                Text(
                    actionLabel,
                    textAlign = TextAlign.Center,
                    maxLines = 3,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            if (secondaryLabel != null && onSecondary != null) {
                Spacer(Modifier.height(8.dp))
                OutlinedButton(onClick = onSecondary) {
                    Text(secondaryLabel, textAlign = TextAlign.Center)
                }
            }
        }
    }
}
