package com.bettertalker.app.beta.backup

import android.database.sqlite.SQLiteDatabase
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import org.json.JSONObject
import org.junit.Test
import org.junit.runner.RunWith

/**
 * P12.1 — captura da beta.1 INSTALADA, sem seed sintético.
 *
 * Pré-condição operacional: D executa `adb shell am force-stop
 * com.bettertalker.app` imediatamente antes da instrumentação e autoriza
 * explicitamente o backup. O teste não abre o DB do alvo; apenas copia.
 */
@RunWith(AndroidJUnit4::class)
class P121BackupTest {

    private val inst = InstrumentationRegistry.getInstrumentation()
    private val target = inst.targetContext
    private val testCtx = inst.context

    @Test
    fun captureInstalledBeta1() {
        P121Check.assertTargetRelease(target, P121BackupSupport.Run.expectedVersionCode())
        require(P121BackupSupport.Run.bool("p121Backup")) {
            "captureInstalledBeta1 exige -e p121Backup true"
        }
        P121BackupSupport.Run.requireAuthorized()
        val runId = P121BackupSupport.Run.runId()
        val root = File(P121BackupSupport.exportBase(testCtx), runId)
        check(!root.exists()) {
            "destino já existe; escolha outro p121RunId"
        }
        val app = P121BackupSupport.appInfo(target)
        val result = P121BackupSupport.backup(
            sourceFilesRoot = target.filesDir,
            databaseFile = target.getDatabasePath(P121BackupSupport.DB_NAME),
            exportRoot = root,
            appInfo = app,
        )
        println(
            "P121_BACKUP_OK path=${root.absolutePath} " +
                "files=${result.manifest.getJSONArray("files").length()}",
        )
    }

    @Test
    fun restoreInstalledFromSnapshot() {
        P121Check.assertTargetRelease(target, P121BackupSupport.Run.expectedVersionCode())
        require(P121BackupSupport.Run.bool("p121Restore")) {
            "restoreInstalledFromSnapshot exige -e p121Restore true"
        }
        P121BackupSupport.Run.requireAuthorized()
        val runId = P121BackupSupport.Run.runId()
        val root = File(P121BackupSupport.exportBase(testCtx), runId)
        val confirm = P121BackupSupport.Run.requireArg("p121ConfirmSha256")
        val restored = P121BackupSupport.restore(
            exportRoot = root,
            targetFilesRoot = target.filesDir,
            targetDatabaseFile = target.getDatabasePath(P121BackupSupport.DB_NAME),
            expectedManifestSha256 = confirm,
        )
        println(
            "P121_RESTORE_OK userVersion=${restored.getInt("userVersion")} " +
                "integrity=${restored.getString("integrity")}",
        )
    }
}

/**
 * P12.1 — ensaio de backup/restore em DB e arquivos exclusivamente sintéticos.
 * Usa o contexto do test APK, nunca o DB/dados do app instalado.
 */
@RunWith(AndroidJUnit4::class)
class P121SyntheticRecoveryTest {

    @Test
    fun rehearsesBackupAndRestoreWithSyntheticData() {
        val testCtx = InstrumentationRegistry.getInstrumentation().context
        val base = File(testCtx.cacheDir, "p121-synth-${System.nanoTime()}").apply { mkdirs() }
        try {
            val source = File(base, "source").apply { mkdirs() }
            val dbFile = File(source, "databases/${P121BackupSupport.DB_NAME}")
            dbFile.parentFile?.mkdirs()
            seedSyntheticDb(dbFile)
            writeSyntheticFile(File(source, "files/publicacoes/anexo.txt"), "P121-SYNTH anexo")
            writeSyntheticFile(File(source, "files/images/nota/imagem.png"), "P121-SYNTH imagem")
            writeSyntheticFile(File(source, "files/backups/pre-import.zip"), "P121-SYNTH backup")

            val export = File(base, "export")
            val app = JSONObject()
                .put("package", "com.bettertalker.app")
                .put("versionCode", 82)
                .put("versionName", "6.1.1-beta.1")
                .put("synthetic", true)
            val backup = P121BackupSupport.backup(source, dbFile, export, app)
            check(File(export, "manifest.json").isFile)
            check(File(export, "SHA256SUMS").isFile)
            check(backup.manifest.getJSONObject("quiescence").getBoolean("sourceFingerprintStable"))

            val restoredRoot = File(base, "restored").apply { mkdirs() }
            val restoredDb = File(restoredRoot, "databases/${P121BackupSupport.DB_NAME}")
            val manifestSha = P121BackupSupport.sha256File(File(export, "manifest.json"))
            val restored = P121BackupSupport.restore(
                exportRoot = export,
                targetFilesRoot = restoredRoot,
                targetDatabaseFile = restoredDb,
                expectedManifestSha256 = manifestSha,
            )
            check(restored.getString("integrity") == "ok")
            check(restored.getInt("foreignKeyViolations") == 0)

            SQLiteDatabase.openDatabase(
                restoredDb.absolutePath, null, SQLiteDatabase.OPEN_READONLY,
            ).use { db ->
                db.rawQuery("SELECT COUNT(*) FROM notes", null).use { c ->
                    check(c.moveToFirst() && c.getInt(0) == 2) {
                        "notas sintéticas não sobreviveram ao restore"
                    }
                }
            }
            check(File(restoredRoot, "publicacoes/anexo.txt").readText() == "P121-SYNTH anexo")
            check(File(restoredRoot, "images/nota/imagem.png").readText() == "P121-SYNTH imagem")
            println("P121_SYNTHETIC_RECOVERY_OK")
        } finally {
            base.deleteRecursively()
        }
    }

    private fun seedSyntheticDb(dbFile: File) {
        SQLiteDatabase.openOrCreateDatabase(dbFile, null).use { db ->
            db.execSQL("PRAGMA user_version=27")
            db.execSQL(
                "CREATE TABLE notes (id TEXT PRIMARY KEY, title TEXT NOT NULL, " +
                    "updatedAt INTEGER NOT NULL)",
            )
            db.execSQL("INSERT INTO notes VALUES ('p121-synth-1','P121-SYNTH um',1)")
            db.execSQL("INSERT INTO notes VALUES ('p121-synth-2','P121-SYNTH dois',2)")
            db.execSQL(
                "CREATE TABLE chat_messages (id TEXT PRIMARY KEY, noteId TEXT NOT NULL, " +
                    "payload TEXT NOT NULL)",
            )
            db.execSQL("INSERT INTO chat_messages VALUES ('p121-synth-msg','p121-synth-1','P121-SYNTH payload')")
        }
    }

    private fun writeSyntheticFile(file: File, content: String) {
        file.parentFile?.mkdirs()
        file.writeText(content, Charsets.UTF_8)
    }
}
