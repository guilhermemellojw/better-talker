package com.bettertalker.app.data.voice

import android.Manifest
import android.app.AppOpsManager
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.SensorPrivacyManager
import android.os.Build
import android.os.Process
import androidx.core.content.ContextCompat

/** Evidência positiva de que a captura de microfone está indisponível. */
enum class MicCaptureBlockReason {
    PERMISSION_DENIED,
    APP_OP_DENIED,
    MIC_PRIVACY_ENABLED,
}

data class MicCaptureBlock(
    val reason: MicCaptureBlockReason,
    val message: String,
)

/**
 * P36D-N1: decisão pura sobre indisponibilidade de captura.
 *
 * Só retorna bloqueio quando há evidência positiva; silêncio do usuário NÃO é
 * evidência. A sonda Android mapeia sinais para estes booleans.
 */
internal fun detectMicCaptureBlock(
    permissionGranted: Boolean,
    appOpBlocked: Boolean,
    micPrivacyEnabled: Boolean,
): MicCaptureBlock? {
    if (!permissionGranted) {
        return MicCaptureBlock(
            MicCaptureBlockReason.PERMISSION_DENIED,
            "Permita o microfone para usar a análise de fala.",
        )
    }
    if (appOpBlocked) {
        return MicCaptureBlock(
            MicCaptureBlockReason.APP_OP_DENIED,
            "O acesso ao microfone está bloqueado neste aparelho. Verifique a permissão do microfone e toque em Retomar.",
        )
    }
    if (micPrivacyEnabled) {
        return MicCaptureBlock(
            MicCaptureBlockReason.MIC_PRIVACY_ENABLED,
            "O microfone está desativado pela privacidade do aparelho. Ative-o e toque em Retomar.",
        )
    }
    return null
}

/** Mapeamento puro: AppOp bloqueado apenas em modos explicitamente negados. */
internal fun isAppOpRecordAudioBlocked(appOpMode: Int): Boolean =
    appOpMode == AppOpsManager.MODE_IGNORED || appOpMode == AppOpsManager.MODE_ERRORED

/** Sonda Android: lê sinais positivos disponíveis sem observar captura de outro UID. */
internal object MicCaptureProbe {
    fun check(context: Context): MicCaptureBlock? {
        val permissionGranted = ContextCompat.checkSelfPermission(
            context, Manifest.permission.RECORD_AUDIO,
        ) == PackageManager.PERMISSION_GRANTED
        val appOps = context.getSystemService(Context.APP_OPS_SERVICE) as? AppOpsManager
        val appOpMode = if (appOps != null) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                appOps.unsafeCheckOpNoThrow(
                    AppOpsManager.OPSTR_RECORD_AUDIO,
                    Process.myUid(),
                    context.packageName,
                )
            } else {
                @Suppress("DEPRECATION")
                appOps.checkOpNoThrow(
                    AppOpsManager.OPSTR_RECORD_AUDIO,
                    Process.myUid(),
                    context.packageName,
                )
            }
        } else {
            AppOpsManager.MODE_ALLOWED
        }
        val micPrivacyEnabled = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val spm = context.getSystemService(SensorPrivacyManager::class.java)
            runCatching {
                val method = spm?.javaClass?.getMethod("isSensorPrivacyEnabled", Int::class.javaPrimitiveType)
                val micSensor = SensorPrivacyManager.Sensors.MICROPHONE
                method?.invoke(spm, micSensor) == true
            }.getOrDefault(false)
        } else {
            false
        }
        return detectMicCaptureBlock(
            permissionGranted = permissionGranted,
            appOpBlocked = isAppOpRecordAudioBlocked(appOpMode),
            micPrivacyEnabled = micPrivacyEnabled,
        )
    }
}