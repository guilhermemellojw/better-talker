package com.bettertalker.app.beta.backup

import android.content.Context
import android.content.pm.PackageManager
import android.database.sqlite.SQLiteDatabase
import android.os.Build
import android.os.Process
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import org.json.JSONArray
import org.json.JSONObject

/**
 * P12.1 — backup mínimo da beta.1 instalada, SEM seed e SEM abrir o DB do app.
 *
 * O app deve estar force-stopped antes da instrumentação. O teste apenas copia
 * o DB (db + wal + shm), anexos, imagens e backups; a cópia é verificada com
 * SQLite read-only. Nenhum arquivo do alvo é escrito/limpo.
 */
object P121BackupSupport {

    const val SCHEMA = "BT-P121-SAFE-BACKUP-V1"
    const val DB_NAME = "better-talker.db"
    val DATA_DIRS = listOf("publicacoes", "images", "backups")
    val TABLES = listOf(
        "folders", "notes", "attachments", "passages", "publication_units",
        "tombstones", "outlines", "chat_messages", "s34_outlines",
        "s34_sections", "s34_subsections", "s34_references",
        "speech_sections", "sub_points", "note_images", "image_backups",
        "decision_records",
    )

    data class Result(val root: File, val manifest: JSONObject)

    fun backup(
        sourceFilesRoot: File,
        databaseFile: File,
        exportRoot: File,
        appInfo: JSONObject,
    ): Result {
        require(databaseFile.isFile) { "DB de origem ausente" }
        require(!exportRoot.exists()) { "destino já existe; use outro runId" }
        exportRoot.mkdirs()
        val dbOut = File(exportRoot, "db").apply { mkdirs() }
        val filesOut = File(exportRoot, "files").apply { mkdirs() }

        val before = sourceFingerprint(sourceFilesRoot, databaseFile)
        copyDatabase(databaseFile, dbOut)
        DATA_DIRS.forEach { name ->
            copyDir(File(sourceFilesRoot, name), File(filesOut, name))
        }
        val after = sourceFingerprint(sourceFilesRoot, databaseFile)
        check(before == after) {
            "origem mudou durante a cópia; force-stop o app e repita"
        }

        val dbCopy = File(dbOut, DB_NAME)
        val dbCheck = verifyDatabase(dbCopy)
        check(dbCheck.getString("integrity") == "ok") { "DB copiado não passou no integrity_check" }
        check(dbCheck.getInt("foreignKeyViolations") == 0) { "DB copiado tem FK violations" }

        val files = fileInventory(exportRoot)
        val manifest = JSONObject()
            .put("schema", SCHEMA)
            .put("runId", exportRoot.name)
            .put("createdAt", utcNow())
            .put("app", appInfo)
            .put("quiescence", JSONObject()
                .put("forcedStopRequired", true)
                .put("sourceFingerprintStable", true)
                .put("sourceFingerprint", before))
            .put("db", dbCheck)
            .put("files", files)
            .put("notes", "snapshot sem seed; copiar db+wal+shm e files/publicacoes|images|backups")
        writeJson(File(exportRoot, "manifest.json"), manifest)
        writeSums(exportRoot, files)
        return Result(exportRoot, manifest)
    }

    fun restore(
        exportRoot: File,
        targetFilesRoot: File,
        targetDatabaseFile: File,
        expectedManifestSha256: String,
    ): JSONObject {
        val manifestFile = File(exportRoot, "manifest.json")
        require(manifestFile.isFile) { "manifest.json ausente" }
        require(sha256File(manifestFile).equals(expectedManifestSha256, ignoreCase = true)) {
            "manifest.json não confere com o SHA confirmado"
        }
        val manifest = JSONObject(manifestFile.readText(Charsets.UTF_8))
        verifyManifestFiles(exportRoot, manifest)
        val dbSource = File(exportRoot, "db")
        val dbCopy = File(dbSource, DB_NAME)
        require(dbCopy.isFile) { "DB do snapshot ausente" }
        val dbCheck = verifyDatabase(dbCopy)
        check(dbCheck.getString("integrity") == "ok") { "snapshot não passou no integrity_check" }

        targetDatabaseFile.parentFile?.mkdirs()
        // WAL/SHM antigos jamais podem sobreviver ao DB restaurado.
        File(targetDatabaseFile.path + "-wal").delete()
        File(targetDatabaseFile.path + "-shm").delete()
        File(targetDatabaseFile.path + "-journal").delete()
        dbSource.listFiles()?.filter { it.isFile }?.forEach { file ->
            file.copyTo(File(targetDatabaseFile.parentFile, file.name), overwrite = true)
        }
        DATA_DIRS.forEach { name ->
            val src = File(exportRoot, "files/$name")
            val dst = File(targetFilesRoot, name)
            dst.deleteRecursively()
            if (src.isDirectory) copyDir(src, dst)
        }
        val restored = verifyDatabase(targetDatabaseFile)
        check(restored.getString("integrity") == "ok") { "DB restaurado não passou no integrity_check" }
        return restored
    }

    fun verifyDatabase(dbFile: File): JSONObject {
        require(dbFile.isFile) { "DB ausente: ${dbFile.name}" }
        val db = SQLiteDatabase.openDatabase(
            dbFile.absolutePath, null, SQLiteDatabase.OPEN_READONLY,
        )
        return try {
            val integrity = queryFirst(db, "PRAGMA integrity_check") ?: "unknown"
            val fkViolations = count(db, "PRAGMA foreign_key_check")
            val userVersion = (queryFirst(db, "PRAGMA user_version") ?: "0").toIntOrNull() ?: 0
            val counts = JSONObject()
            for (table in TABLES) {
                if (tableExists(db, table)) counts.put(table, count(db, "SELECT COUNT(*) FROM `$table`"))
            }
            JSONObject()
                .put("userVersion", userVersion)
                .put("integrity", integrity)
                .put("foreignKeyViolations", fkViolations)
                .put("tableCounts", counts)
        } finally {
            db.close()
        }
    }

    fun appInfo(ctx: Context, expectedPackage: String = "com.bettertalker.app"): JSONObject {
        val pm = ctx.packageManager
        @Suppress("DEPRECATION")
        val info = pm.getPackageInfo(expectedPackage, 0)
        val cert = @Suppress("DEPRECATION")
        info.signatures?.firstOrNull()?.toByteArray()?.let { sha256Hex(it) }
        return JSONObject()
            .put("package", expectedPackage)
            .put("versionCode", info.longVersionCode)
            .put("versionName", info.versionName ?: "")
            .put("uid", Process.myUid())
            .put("certSha256", cert ?: "")
            .put("model", Build.MODEL ?: "")
            .put("api", Build.VERSION.SDK_INT)
            .put("abi", Build.SUPPORTED_ABIS.firstOrNull() ?: "")
    }

    fun exportBase(ctx: Context): File =
        (ctx.getExternalFilesDir("p121") ?: File(ctx.filesDir, "p121")).apply { mkdirs() }

    fun sha256File(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        FileInputStream(file).use { input ->
            val buf = ByteArray(64 * 1024)
            while (true) {
                val n = input.read(buf)
                if (n <= 0) break
                md.update(buf, 0, n)
            }
        }
        return hex(md.digest())
    }

    fun sha256Hex(bytes: ByteArray): String =
        hex(MessageDigest.getInstance("SHA-256").digest(bytes))

    private fun hex(bytes: ByteArray): String =
        bytes.joinToString("") { "%02x".format(it) }

    private fun copyDatabase(source: File, dbOut: File) {
        val dir = source.parentFile ?: error("DB sem diretório")
        for (name in listOf(source.name, source.name + "-wal", source.name + "-shm")) {
            val file = File(dir, name)
            if (file.isFile) file.copyTo(File(dbOut, name), overwrite = true)
        }
    }

    private fun copyDir(src: File, dst: File) {
        dst.mkdirs()
        if (!src.isDirectory) return
        src.walkTopDown().filter { it.isFile }.forEach { file ->
            val rel = file.relativeTo(src).invariantSeparatorsPath
            val target = File(dst, rel)
            target.parentFile?.mkdirs()
            file.copyTo(target, overwrite = true)
        }
    }

    private fun sourceFingerprint(filesRoot: File, databaseFile: File): String {
        val entries = ArrayList<String>()
        val dbDir = databaseFile.parentFile ?: error("DB sem diretório")
        for (name in listOf(databaseFile.name, databaseFile.name + "-wal", databaseFile.name + "-shm")) {
            val file = File(dbDir, name)
            if (file.isFile) entries.add("db/${file.name}:${file.length()}:${file.lastModified()}")
        }
        for (dirName in DATA_DIRS) {
            val root = File(filesRoot, dirName)
            if (root.isDirectory) {
                root.walkTopDown().filter { it.isFile }.forEach { file ->
                    val rel = file.relativeTo(root).invariantSeparatorsPath
                    entries.add("$dirName/$rel:${file.length()}:${file.lastModified()}")
                }
            }
        }
        entries.sort()
        return sha256Hex(entries.joinToString("\n").toByteArray(Charsets.UTF_8))
    }

    private fun fileInventory(root: File): JSONArray {
        val out = JSONArray()
        root.walkTopDown().filter { it.isFile && it.name != "manifest.json" && it.name != "SHA256SUMS" }
            .sortedBy { it.relativeTo(root).invariantSeparatorsPath }
            .forEach { file ->
                out.put(
                    JSONObject()
                        .put("path", file.relativeTo(root).invariantSeparatorsPath)
                        .put("bytes", file.length())
                        .put("sha256", sha256File(file)),
                )
            }
        return out
    }

    private fun verifyManifestFiles(root: File, manifest: JSONObject) {
        val files = manifest.optJSONArray("files") ?: error("manifest sem files")
        for (i in 0 until files.length()) {
            val item = files.getJSONObject(i)
            val rel = item.getString("path")
            require(!rel.startsWith("/") && !rel.split('/').contains("..")) {
                "caminho inválido no manifesto"
            }
            val file = File(root, rel)
            require(file.isFile) { "arquivo do snapshot ausente: $rel" }
            require(file.length() == item.getLong("bytes")) { "tamanho divergente: $rel" }
            require(sha256File(file).equals(item.getString("sha256"), ignoreCase = true)) {
                "hash divergente: $rel"
            }
        }
    }

    private fun writeSums(root: File, files: JSONArray) {
        val manifest = File(root, "manifest.json")
        val out = StringBuilder()
        for (i in 0 until files.length()) {
            val item = files.getJSONObject(i)
            out.append(item.getString("sha256")).append("  ").append(item.getString("path")).append('\n')
        }
        out.append(sha256File(manifest)).append("  manifest.json\n")
        File(root, "SHA256SUMS").writeText(out.toString(), Charsets.UTF_8)
    }

    private fun writeJson(file: File, json: JSONObject) {
        file.writeText(json.toString(2), Charsets.UTF_8)
    }

    private fun queryFirst(db: SQLiteDatabase, sql: String): String? =
        db.rawQuery(sql, null).use { c -> if (c.moveToFirst()) c.getString(0) else null }

    private fun count(db: SQLiteDatabase, sql: String): Int =
        db.rawQuery(sql, null).use { c -> if (c.moveToFirst()) c.getInt(0) else 0 }

    private fun tableExists(db: SQLiteDatabase, table: String): Boolean =
        db.rawQuery(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?",
            arrayOf(table),
        ).use { c -> c.moveToFirst() && c.getInt(0) > 0 }

    private fun utcNow(): String =
        SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("UTC")
        }.format(Date())

    object Run {
        fun arg(name: String): String? =
            InstrumentationRegistry.getArguments().getString(name)

        fun requireArg(name: String): String =
            arg(name)?.takeIf { it.isNotBlank() }
                ?: throw IllegalArgumentException("argumento ausente: $name")

        fun bool(name: String): Boolean = arg(name)?.toBooleanStrictOrNull() ?: false

        fun runId(): String {
            val raw = requireArg("p121RunId")
            require(raw.matches(Regex("[A-Za-z0-9._-]{1,96}"))) { "p121RunId inválido" }
            return raw
        }

        fun expectedVersionCode(): Long =
            arg("p121ExpectVersionCode")?.toLongOrNull() ?: 82L

        fun requireAuthorized() {
            require(bool("p121Authorized")) {
                "p121Authorized=true é obrigatório para dados reais"
            }
        }
    }
}

object P121Check {
    fun assertTargetRelease(ctx: Context, expectedVersionCode: Long = 82L) {
        android.util.Log.i("P121", "target=${ctx.packageName} uid=${Process.myUid()} version=${ctx.packageManager.getPackageInfo(ctx.packageName, 0).longVersionCode}")
        require(ctx.packageName == "com.bettertalker.app") { "alvo não é o pacote release" }
        require(ctx.applicationInfo.uid == Process.myUid()) { "instrumentação fora do UID do app" }
        require(Process.myUid() != 0) { "UID root não permitido" }
        require(
            (ctx.applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) == 0,
        ) { "alvo debuggable; use o release não debuggable" }
        val info = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
        require(info.longVersionCode == expectedVersionCode) {
            "versão ${info.longVersionCode} != esperada $expectedVersionCode"
        }
    }
}
