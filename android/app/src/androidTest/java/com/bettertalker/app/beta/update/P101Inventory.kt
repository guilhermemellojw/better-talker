package com.bettertalker.app.beta.update

import android.content.Context
import android.database.Cursor
import android.os.Build
import android.os.Process
import androidx.room.Room
import androidx.sqlite.db.SupportSQLiteDatabase
import com.bettertalker.app.data.db.AppDatabase
import androidx.test.platform.app.InstrumentationRegistry
import com.bettertalker.app.data.copilot.DeliveryProvenance
import com.bettertalker.app.data.util.ChatCodec
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.File
import java.io.FileInputStream
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import org.json.JSONArray
import org.json.JSONObject

/**
 * BETA-RELEASE/P10.2 — inventário sanitizado da atualização beta.1 → beta.2.
 *
 * Nenhum texto, payload, caminho ou ID bruto é escrito no JSON: as linhas são
 * representadas por SHA-256 canônico e os identificadores por HMAC. O snapshot
 * bruto permanece no sandbox/evidência local, nunca no GitHub.
 */
object P101Inventory {

    const val SCHEMA = "BT-BETA-UPDATE-INVENTORY-V1"
    const val ROW_SCHEMA = "BT-P101-ROW-V1"
    const val TABLE_SCHEMA = "BT-P101-TABLE-V1"
    const val PROV_SCHEMA = "BT-P101-PROVENANCE-V1"
    const val SNAPSHOT_MANIFEST_SCHEMA = "BT-P101-SNAPSHOT-V1"

    data class TableSpec(
        val name: String,
        val pk: String,
        val tier: String,
        val stateColumn: String? = null,
        val includeRows: Boolean = true,
    )

    val TABLES: List<TableSpec> = listOf(
        TableSpec("folders", "id", "T1"),
        TableSpec("notes", "id", "T1"),
        TableSpec("speech_sections", "id", "T1"),
        TableSpec("sub_points", "id", "T1"),
        TableSpec("chat_messages", "id", "T1", stateColumn = "isActive"),
        TableSpec("decision_records", "id", "T1", stateColumn = "decisionState"),
        TableSpec("attachments", "id", "T1"),
        TableSpec("note_images", "id", "T1"),
        TableSpec("image_backups", "imageId", "T1"),
        TableSpec("outlines", "id", "T1"),
        TableSpec("s34_outlines", "id", "T1"),
        TableSpec("s34_sections", "id", "T1"),
        TableSpec("s34_subsections", "id", "T1"),
        TableSpec("s34_references", "id", "T1"),
        TableSpec("tombstones", "id", "T1"),
        TableSpec("passages", "id", "T2", includeRows = false),
        TableSpec("publication_units", "id", "T2", includeRows = false),
        TableSpec("room_master_table", "id", "T0"),
    )

    fun capture(
        db: SupportSQLiteDatabase,
        ctx: Context,
        phase: String,
        runId: String,
        salt: ByteArray,
    ): JSONObject {
        val root = JSONObject()
        root.put("schema", SCHEMA)
        root.put("runId", runId)
        root.put("phase", phase)
        root.put("saltId", sha256Hex(salt))
        root.put("app", appInfo(ctx))
        root.put("db", dbInfo(db))
        root.put("schemaHash", schemaHash(db))
        root.put("tables", tables(db, salt))
        root.put("files", files(ctx, salt))
        root.put("provenance", provenance(db))
        root.put("fileIssues", fileIssues(db))
        root.put("orphans", orphans(db))
        root.put("duplicates", duplicates(db))
        return root
    }

    fun appInfo(ctx: Context): JSONObject {
        val pm = ctx.packageManager
        @Suppress("DEPRECATION")
        val info = pm.getPackageInfo(ctx.packageName, 0)
        val cert = @Suppress("DEPRECATION")
        info.signatures?.firstOrNull()?.toByteArray()?.let { sha256Hex(it) }
        return JSONObject()
            .put("package", ctx.packageName)
            .put("versionCode", info.longVersionCode)
            .put("versionName", info.versionName ?: "")
            .put("uid", Process.myUid())
            .put("certSha256", cert ?: "")
            .put("model", Build.MODEL ?: "")
            .put("api", Build.VERSION.SDK_INT)
            .put("abi", Build.SUPPORTED_ABIS.firstOrNull() ?: "")
    }

    fun dbInfo(db: SupportSQLiteDatabase): JSONObject = JSONObject()
        .put("userVersion", intPragma(db, "PRAGMA user_version"))
        .put("journalMode", stringPragma(db, "PRAGMA journal_mode"))
        .put("integrity", integrity(db))
        .put("foreignKeyViolations", countRows(db, "PRAGMA foreign_key_check"))

    fun dataVersion(db: SupportSQLiteDatabase): Long =
        longPragma(db, "PRAGMA data_version")

    /**
     * FULL checkpoint; retorna [busy, log, checkpointed]. A captura deve
     * abortar se busy != 0.
     */
    fun checkpoint(db: SupportSQLiteDatabase): LongArray {
        db.query("PRAGMA wal_checkpoint(FULL)").use { c ->
            if (!c.moveToFirst()) return longArrayOf(-1, -1, -1)
            return longArrayOf(c.getLong(0), c.getLong(1), c.getLong(2))
        }
    }

    fun vacuumInto(db: SupportSQLiteDatabase, target: File) {
        target.parentFile?.mkdirs()
        if (target.exists() && !target.delete()) {
            throw IllegalStateException("não foi possível remover snapshot anterior")
        }
        val escaped = target.absolutePath.replace("'", "''")
        val sql = "VACUUM INTO '$escaped'"
        try {
            db.execSQL(sql)
        } catch (first: Exception) {
            // Alguns drivers exigem query() para comandos que retornam cursor.
            try {
                db.query(sql).use { }
            } catch (_: Exception) {
                throw first
            }
        }
        if (!target.isFile || target.length() <= 0L) {
            throw IllegalStateException("VACUUM INTO não produziu snapshot")
        }
    }

    fun verifySnapshot(
        snapshot: File,
        ctx: Context,
        phase: String,
        runId: String,
        salt: ByteArray,
    ): JSONObject {
        // FrameworkSQLiteDatabase é internal no AndroidX; abre-se uma CÓPIA
        // do snapshot na pasta de databases com o Room e inventaria a cópia.
        // O arquivo original permanece intocado.
        val name = "p101-verify-${runId}-${phase}-${System.nanoTime()}.db"
        val copy = ctx.getDatabasePath(name)
        copy.parentFile?.mkdirs()
        snapshot.inputStream().use { input ->
            copy.outputStream().use { output -> input.copyTo(output) }
        }
        val db = Room.databaseBuilder(ctx, AppDatabase::class.java, name)
            .allowMainThreadQueries()
            .build()
        return try {
            capture(db.openHelper.readableDatabase, ctx, "$phase-snapshot", runId, salt)
        } finally {
            db.close()
            ctx.deleteDatabase(name)
        }
    }

    fun writeJson(file: File, json: JSONObject) {
        file.parentFile?.mkdirs()
        file.writeText(json.toString(2), Charsets.UTF_8)
    }

    fun readJson(file: File): JSONObject = JSONObject(file.readText(Charsets.UTF_8))

    fun sha256File(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        FileInputStream(file).use { input ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val read = input.read(buffer)
                if (read <= 0) break
                md.update(buffer, 0, read)
            }
        }
        return hex(md.digest())
    }

    fun sha256Hex(value: String): String =
        sha256Hex(value.toByteArray(Charsets.UTF_8))

    fun sha256Hex(value: ByteArray): String {
        val md = MessageDigest.getInstance("SHA-256")
        return hex(md.digest(value))
    }

    fun hmacHex(salt: ByteArray, value: String): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(salt, "HmacSHA256"))
        return hex(mac.doFinal(value.toByteArray(Charsets.UTF_8)))
    }

    private fun hex(bytes: ByteArray): String =
        bytes.joinToString("") { "%02x".format(it) }

    private fun tables(db: SupportSQLiteDatabase, salt: ByteArray): JSONObject {
        val root = JSONObject()
        for (spec in TABLES) {
            root.put(spec.name, table(db, spec, salt))
        }
        return root
    }

    private fun table(db: SupportSQLiteDatabase, spec: TableSpec, salt: ByteArray): JSONObject {
        if (!tableExists(db, spec.name)) {
            return JSONObject()
                .put("count", 0)
                .put("hash", sha256Hex("$TABLE_SCHEMA\n${spec.name}\n0\n"))
                .put("tier", spec.tier)
        }

        val hashes = ArrayList<String>()
        val rows = JSONArray()
        val states = JSONObject()
        var count = 0
        db.query("SELECT * FROM `${spec.name}` ORDER BY `${spec.pk}`").use { c ->
            val names = c.columnNames
            val pkIndex = c.getColumnIndexOrThrow(spec.pk)
            val stateIndex = spec.stateColumn?.let { c.getColumnIndex(it) } ?: -1
            while (c.moveToNext()) {
                count++
                val pk = c.getString(pkIndex) ?: ""
                val canonical = canonicalRow(spec.name, pk, c, names)
                val rowHash = sha256Hex(canonical)
                hashes.add(rowHash)
                if (stateIndex >= 0) {
                    val state = stateOf(c, stateIndex, spec.name)
                    states.put(state, states.optInt(state, 0) + 1)
                }
                if (spec.includeRows) {
                    rows.put(
                        JSONObject()
                            .put("key", hmacHex(salt, "${spec.name}\u0000$pk"))
                            .put("hash", rowHash),
                    )
                }
            }
        }
        hashes.sort()
        val tableHash = sha256Hex(
            "$TABLE_SCHEMA\n${spec.name}\n$count\n" + hashes.joinToString("\n"),
        )
        val out = JSONObject()
            .put("count", count)
            .put("hash", tableHash)
            .put("tier", spec.tier)
        if (states.length() > 0) out.put("byState", states)
        if (spec.includeRows) {
            out.put("rows", sortRows(rows))
        }
        return out
    }

    private fun sortRows(rows: JSONArray): JSONArray {
        val list = (0 until rows.length()).map { rows.getJSONObject(it) }
            .sortedBy { it.getString("key") }
        return JSONArray().apply { list.forEach { put(it) } }
    }

    private fun stateOf(c: Cursor, index: Int, table: String): String {
        return when (c.getType(index)) {
            Cursor.FIELD_TYPE_INTEGER -> if (c.getLong(index) != 0L) "active" else "inactive"
            Cursor.FIELD_TYPE_STRING -> c.getString(index) ?: "null"
            Cursor.FIELD_TYPE_NULL -> "null"
            else -> if (table == "chat_messages") "inactive" else "other"
        }
    }

    private fun schemaHash(db: SupportSQLiteDatabase): String {
        val out = ByteArrayOutputStream()
        val data = DataOutputStream(out)
        data.writeBytes("BT-P101-SCHEMA-V1\n")
        db.query(
            "SELECT type,name,tbl_name,sql FROM sqlite_master " +
                "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name",
        ).use { c ->
            while (c.moveToNext()) {
                writeString(data, c.getString(0))
                writeString(data, c.getString(1))
                writeString(data, c.getString(2))
                writeString(data, c.getString(3))
            }
        }
        for (spec in TABLES) {
            if (!tableExists(db, spec.name)) continue
            data.writeBytes("TABLE ${spec.name}\n")
            db.query("PRAGMA table_info(`${spec.name}`)").use { c ->
                while (c.moveToNext()) {
                    writeString(data, c.getString(c.getColumnIndexOrThrow("name")))
                    writeString(data, c.getString(c.getColumnIndexOrThrow("type")))
                    writeString(data, c.getString(c.getColumnIndexOrThrow("notnull")))
                    writeString(data, c.getString(c.getColumnIndexOrThrow("dflt_value")))
                    writeString(data, c.getString(c.getColumnIndexOrThrow("pk")))
                }
            }
        }
        data.flush()
        return sha256Hex(out.toByteArray())
    }

    private fun files(ctx: Context, salt: ByteArray): JSONObject {
        val root = JSONObject()
        root.put("attachments", filesOf(File(ctx.filesDir, "publicacoes"), "attachments", salt))
        root.put("images", filesOf(File(ctx.filesDir, "images"), "images", salt))
        root.put("backups", filesOf(File(ctx.filesDir, "backups"), "backups", salt))
        return root
    }

    private fun filesOf(root: File, area: String, salt: ByteArray): JSONObject {
        val items = ArrayList<JSONObject>()
        var totalBytes = 0L
        if (root.isDirectory) {
            root.walkTopDown()
                .filter { it.isFile }
                .sortedBy { it.relativeTo(root).invariantSeparatorsPath }
                .forEach { file ->
                    val rel = file.relativeTo(root).invariantSeparatorsPath
                    val hash = sha256File(file)
                    totalBytes += file.length()
                    items.add(
                        JSONObject()
                            .put("key", hmacHex(salt, "$area\u0000$rel"))
                            .put("bytes", file.length())
                            .put("sha256", hash),
                    )
                }
        }
        val canonical = items.joinToString("\n") {
            "${it.getString("key")}:${it.getLong("bytes")}:${it.getString("sha256")}"
        }
        return JSONObject()
            .put("count", items.size)
            .put("bytes", totalBytes)
            .put("hash", sha256Hex("BT-P101-FILES-V1\n$area\n$canonical"))
            .put("items", JSONArray().apply { items.forEach { put(it) } })
    }

    private fun provenance(db: SupportSQLiteDatabase): JSONObject {
        var valid = 0
        var invalid = 0
        var rejected = 0
        val hashes = ArrayList<String>()
        db.query("SELECT payload FROM chat_messages ORDER BY id").use { c ->
            var index = 0
            while (c.moveToNext()) {
                index++
                val map = ChatCodec.unescMap(c.getString(0) ?: "")
                val p = DeliveryProvenance.fromPayload(map)
                if (p == null) {
                    if (map.containsKey(DeliveryProvenance.KEY) ||
                        map.containsKey(DeliveryProvenance.KEY_SHA256)
                    ) {
                        invalid++
                    }
                } else {
                    valid++
                    if (p.rejected) rejected++
                    hashes.add(provenanceHash(p, index))
                }
            }
        }
        hashes.sort()
        return JSONObject()
            .put("valid", valid)
            .put("invalid", invalid)
            .put("rejected", rejected)
            .put("hash", sha256Hex("$PROV_SCHEMA\n" + hashes.joinToString("\n")))
    }

    private fun provenanceHash(p: DeliveryProvenance, ordinal: Int): String {
        val corpus = p.corpus.joinToString("\u0001") { sha256Hex(it) }
        val refs = p.questionRefs.joinToString("\u0001") { sha256Hex(it) }
        return sha256Hex(
            "$PROV_SCHEMA\n$ordinal\n${p.messageId}\n${p.turnId}\n${p.noteId}\n" +
                "${p.scopeId}\n${p.targetKey}\n${p.contentSha256}\n${p.boundAt}\n" +
                "${p.sourceMessageId}\n${p.rejected}\n${sha256Hex(corpus)}\n${sha256Hex(refs)}",
        )
    }

    private fun orphans(db: SupportSQLiteDatabase): JSONObject = JSONObject()
        .put(
            "speechSectionNoteMissing",
            count(
                db,
                "SELECT COUNT(*) FROM speech_sections s LEFT JOIN notes n ON n.id=s.noteId " +
                    "WHERE n.id IS NULL",
            ),
        )
        .put(
            "subPointSectionMissing",
            count(
                db,
                "SELECT COUNT(*) FROM sub_points p LEFT JOIN speech_sections s " +
                    "ON s.id=p.sectionId WHERE s.id IS NULL",
            ),
        )
        .put(
            "chatNoteMissing",
            count(
                db,
                "SELECT COUNT(*) FROM chat_messages c LEFT JOIN notes n ON n.id=c.noteId " +
                    "WHERE n.id IS NULL",
            ),
        )
        .put(
            "decisionNoteMissing",
            count(
                db,
                "SELECT COUNT(*) FROM decision_records d LEFT JOIN notes n ON n.id=d.noteId " +
                    "WHERE n.id IS NULL",
            ),
        )
        .put(
            "decisionSectionMissing",
            count(
                db,
                "SELECT COUNT(*) FROM decision_records d LEFT JOIN speech_sections s " +
                    "ON s.id=d.sectionId WHERE d.sectionId IS NOT NULL AND s.id IS NULL",
            ),
        )
        .put(
            "decisionOriginalSectionMissing",
            count(
                db,
                "SELECT COUNT(*) FROM decision_records d LEFT JOIN speech_sections s " +
                    "ON s.id=d.originalSectionId " +
                    "WHERE d.originalSectionId IS NOT NULL AND s.id IS NULL",
            ),
        )
        .put(
            "decisionCandidateSectionMissing",
            count(
                db,
                "SELECT COUNT(*) FROM decision_records d LEFT JOIN speech_sections s " +
                    "ON s.id=d.candidateSectionId " +
                    "WHERE d.candidateSectionId IS NOT NULL AND s.id IS NULL",
            ),
        )
        .put(
            "attachmentNoteMissing",
            count(
                db,
                "SELECT COUNT(*) FROM attachments a LEFT JOIN notes n ON n.id=a.noteId " +
                    "WHERE a.noteId IS NOT NULL AND n.id IS NULL",
            ),
        )
        .put(
            "outlineNoteMissing",
            count(
                db,
                "SELECT COUNT(*) FROM outlines o LEFT JOIN notes n ON n.id=o.noteId " +
                    "WHERE n.id IS NULL",
            ),
        )
        .put(
            "imageNoteMissing",
            count(
                db,
                "SELECT COUNT(*) FROM note_images i LEFT JOIN notes n ON n.id=i.noteId " +
                    "WHERE n.id IS NULL",
            ),
        )
        .put(
            "imageSectionMissing",
            count(
                db,
                "SELECT COUNT(*) FROM note_images i LEFT JOIN speech_sections s " +
                    "ON s.id=i.sectionId WHERE i.sectionId IS NOT NULL AND s.id IS NULL",
            ),
        )
        .put(
            "publicationUnitAttachmentMissing",
            count(
                db,
                "SELECT COUNT(*) FROM publication_units u LEFT JOIN attachments a " +
                    "ON a.id=u.attachmentId WHERE a.id IS NULL",
            ),
        )
        .put(
            "passageAttachmentMissing",
            count(
                db,
                "SELECT COUNT(*) FROM passages p LEFT JOIN attachments a " +
                    "ON a.id=p.attachmentId WHERE a.id IS NULL",
            ),
        )


    private fun fileIssues(db: SupportSQLiteDatabase): JSONObject {
        var attachmentMissing = 0
        var attachmentHashMismatch = 0
        db.query("SELECT appPath, sha256 FROM attachments").use { c ->
            while (c.moveToNext()) {
                val path = c.getString(0)?.takeIf { it.isNotBlank() } ?: continue
                val expected = c.getString(1)?.takeIf { it.isNotBlank() }
                val file = File(path)
                if (!file.isFile) {
                    attachmentMissing++
                    continue
                }
                if (expected != null && !expected.equals(sha256File(file), true)) {
                    attachmentHashMismatch++
                }
            }
        }
        var imageMissing = 0
        db.query("SELECT path FROM note_images").use { c ->
            while (c.moveToNext()) {
                val path = c.getString(0)?.takeIf { it.isNotBlank() } ?: continue
                if (!File(path).isFile) imageMissing++
            }
        }
        return JSONObject()
            .put("attachmentMissing", attachmentMissing)
            .put("attachmentHashMismatch", attachmentHashMismatch)
            .put("imageMissing", imageMissing)
    }

    private fun duplicates(db: SupportSQLiteDatabase): Int {
        var total = 0
        for (spec in TABLES) {
            if (!tableExists(db, spec.name)) continue
            total += count(
                db,
                "SELECT COUNT(*) - COUNT(DISTINCT `${spec.pk}`) FROM `${spec.name}`",
            )
        }
        return total
    }

    private fun tableExists(db: SupportSQLiteDatabase, table: String): Boolean =
        count(
            db,
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?",
            arrayOf(table),
        ) > 0

    private fun countRows(db: SupportSQLiteDatabase, sql: String): Int =
        count(db, sql)

    private fun count(
        db: SupportSQLiteDatabase,
        sql: String,
        args: Array<out Any?>? = null,
    ): Int {
        val cursor = if (args == null) db.query(sql) else db.query(sql, args)
        cursor.use { c ->
            return if (c.moveToFirst()) c.getInt(0) else 0
        }
    }

    private fun intPragma(db: SupportSQLiteDatabase, sql: String): Int =
        db.query(sql).use { c -> if (c.moveToFirst()) c.getInt(0) else 0 }

    private fun longPragma(db: SupportSQLiteDatabase, sql: String): Long =
        db.query(sql).use { c -> if (c.moveToFirst()) c.getLong(0) else 0L }

    private fun stringPragma(db: SupportSQLiteDatabase, sql: String): String =
        db.query(sql).use { c -> if (c.moveToFirst()) c.getString(0) ?: "" else "" }

    private fun integrity(db: SupportSQLiteDatabase): String {
        val values = ArrayList<String>()
        db.query("PRAGMA integrity_check").use { c ->
            while (c.moveToNext()) values.add(c.getString(0) ?: "")
        }
        return if (values.size == 1) values[0] else values.joinToString(" | ")
    }

    private fun canonicalRow(
        table: String,
        pk: String,
        c: Cursor,
        names: Array<String>,
    ): ByteArray {
        val out = ByteArrayOutputStream()
        val data = DataOutputStream(out)
        data.writeBytes("$ROW_SCHEMA\n$table\n")
        writeString(data, pk)
        for (i in names.indices) {
            writeString(data, names[i])
            writeValue(data, c, i)
        }
        data.flush()
        return out.toByteArray()
    }

    private fun writeValue(data: DataOutputStream, c: Cursor, index: Int) {
        when (c.getType(index)) {
            Cursor.FIELD_TYPE_NULL -> data.writeByte(0)
            Cursor.FIELD_TYPE_INTEGER -> {
                data.writeByte(1)
                data.writeLong(c.getLong(index))
            }
            Cursor.FIELD_TYPE_FLOAT -> {
                data.writeByte(2)
                data.writeLong(java.lang.Double.doubleToLongBits(c.getDouble(index)))
            }
            Cursor.FIELD_TYPE_STRING -> {
                data.writeByte(3)
                writeBytes(data, (c.getString(index) ?: "").toByteArray(Charsets.UTF_8))
            }
            Cursor.FIELD_TYPE_BLOB -> {
                data.writeByte(4)
                writeBytes(data, c.getBlob(index) ?: ByteArray(0))
            }
            else -> data.writeByte(5)
        }
    }

    private fun writeString(data: DataOutputStream, value: String?) =
        writeBytes(data, (value ?: "").toByteArray(Charsets.UTF_8))

    private fun writeBytes(data: DataOutputStream, bytes: ByteArray) {
        data.writeInt(bytes.size)
        data.write(bytes)
    }

    /**
     * Parâmetros/paths do run. O runId é sanitizado; o salt é persistido no
     * sandbox para que before/after usem o mesmo HMAC sem ir ao GitHub.
     */
    object Run {
        fun arg(name: String): String? =
            InstrumentationRegistry.getArguments().getString(name)

        fun requireArg(name: String): String =
            arg(name)?.takeIf { it.isNotBlank() }
                ?: throw IllegalArgumentException("argumento ausente: $name")

        fun runId(): String {
            val raw = requireArg("p101RunId")
            require(raw.matches(Regex("[A-Za-z0-9._-]{1,96}"))) {
                "p101RunId inválido"
            }
            return raw
        }

        fun phase(): String {
            val raw = requireArg("p101Phase")
            require(raw == "before" || raw == "after") { "p101Phase deve ser before|after" }
            return raw
        }

        fun dir(ctx: Context): File =
            File(ctx.filesDir, "p101/${runId()}").apply { mkdirs() }

        fun snapshot(ctx: Context, phase: String): File =
            File(dir(ctx), "$phase.db")

        fun inventory(ctx: Context, phase: String): File =
            File(dir(ctx), "$phase-inventory.json")

        fun manifest(ctx: Context, phase: String): File =
            File(dir(ctx), "$phase-manifest.json")

        fun compare(ctx: Context, name: String = "compare.json"): File =
            File(dir(ctx), name)

        fun salt(ctx: Context): ByteArray {
            val supplied = arg("p101SaltHex")
            if (supplied != null) {
                require(supplied.matches(Regex("[0-9a-fA-F]{64}"))) {
                    "p101SaltHex inválido"
                }
                return supplied.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
            }
            val file = File(dir(ctx), "salt.hex")
            if (file.isFile) {
                val text = file.readText(Charsets.UTF_8).trim()
                require(text.matches(Regex("[0-9a-fA-F]{64}"))) { "salt local inválido" }
                return text.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
            }
            val salt = ByteArray(32).also { SecureRandom().nextBytes(it) }
            file.writeText(hex(salt), Charsets.UTF_8)
            return salt
        }

        fun saltHex(salt: ByteArray): String = hex(salt)

        fun bool(name: String): Boolean =
            arg(name)?.toBooleanStrictOrNull() ?: false
    }
}

/**
 * Comparador before/after/restore. Só olha contagens, digests e mapas
 * HMAC; nunca compara conteúdo textual (que não existe no inventário).
 */
object P101Compare {

    fun compare(before: JSONObject, after: JSONObject): JSONObject {
        val mismatches = JSONArray()
        fun check(ok: Boolean, message: String) {
            if (!ok) mismatches.put(message)
        }

        check(before.optString("schema") == after.optString("schema"), "schema")
        check(before.optString("saltId") == after.optString("saltId"), "saltId")
        check(before.optString("schemaHash") == after.optString("schemaHash"), "schemaHash")

        val appBefore = before.optJSONObject("app") ?: JSONObject()
        val appAfter = after.optJSONObject("app") ?: JSONObject()
        check(appBefore.optString("package") == appAfter.optString("package"), "app.package")
        check(appBefore.optString("certSha256") == appAfter.optString("certSha256"), "app.cert")
        check(appBefore.optLong("uid") == appAfter.optLong("uid"), "app.uid")

        val dbBefore = before.optJSONObject("db") ?: JSONObject()
        val dbAfter = after.optJSONObject("db") ?: JSONObject()
        check(dbBefore.optInt("userVersion") == dbAfter.optInt("userVersion"), "db.userVersion")
        check(dbBefore.optString("integrity") == "ok", "db.integrity.before")
        check(dbAfter.optString("integrity") == "ok", "db.integrity.after")
        check(dbBefore.optInt("foreignKeyViolations") == 0, "db.fkViolations.before")
        check(dbAfter.optInt("foreignKeyViolations") == 0, "db.fkViolations.after")

        val tablesBefore = before.optJSONObject("tables") ?: JSONObject()
        val tablesAfter = after.optJSONObject("tables") ?: JSONObject()
        for (name in tablesBefore.keys()) {
            val b = tablesBefore.optJSONObject(name)
            val a = tablesAfter.optJSONObject(name)
            if (b == null || a == null) {
                check(false, "tables.$name.missing")
                continue
            }
            check(b.optInt("count") == a.optInt("count"), "tables.$name.count")
            check(b.optString("hash") == a.optString("hash"), "tables.$name.hash")
            check(b.optString("tier") == a.optString("tier"), "tables.$name.tier")
            check(jsonMapEquals(b.optJSONObject("byState"), a.optJSONObject("byState")), "tables.$name.byState")
            check(rowMapsEqual(b.optJSONArray("rows"), a.optJSONArray("rows")), "tables.$name.rows")
        }
        for (name in tablesAfter.keys()) {
            check(tablesBefore.has(name), "tables.$name.extra")
        }

        val filesBefore = before.optJSONObject("files") ?: JSONObject()
        val filesAfter = after.optJSONObject("files") ?: JSONObject()
        for (area in filesBefore.keys()) {
            val b = filesBefore.optJSONObject(area)
            val a = filesAfter.optJSONObject(area)
            if (b == null || a == null) {
                check(false, "files.$area.missing")
                continue
            }
            check(b.optInt("count") == a.optInt("count"), "files.$area.count")
            check(b.optLong("bytes") == a.optLong("bytes"), "files.$area.bytes")
            check(b.optString("hash") == a.optString("hash"), "files.$area.hash")
            check(fileMapsEqual(b.optJSONArray("items"), a.optJSONArray("items")), "files.$area.items")
        }
        for (area in filesAfter.keys()) {
            check(filesBefore.has(area), "files.$area.extra")
        }

        val pBefore = before.optJSONObject("provenance") ?: JSONObject()
        val pAfter = after.optJSONObject("provenance") ?: JSONObject()
        check(pBefore.optInt("valid") == pAfter.optInt("valid"), "provenance.valid")
        check(pBefore.optInt("invalid") == pAfter.optInt("invalid"), "provenance.invalid")
        check(pBefore.optInt("rejected") == pAfter.optInt("rejected"), "provenance.rejected")
        check(pBefore.optString("hash") == pAfter.optString("hash"), "provenance.hash")

        check(jsonMapEquals(before.optJSONObject("fileIssues"), after.optJSONObject("fileIssues")), "fileIssues")
        check(jsonMapEquals(before.optJSONObject("orphans"), after.optJSONObject("orphans")), "orphans")
        check(before.optInt("duplicates") == after.optInt("duplicates"), "duplicates")

        return JSONObject()
            .put("schema", "BT-P101-COMPARE-V1")
            .put("verdict", if (mismatches.length() == 0) "PASS" else "FAIL")
            .put("mismatchCount", mismatches.length())
            .put("mismatches", mismatches)
    }

    private fun jsonMapEquals(a: JSONObject?, b: JSONObject?): Boolean {
        if (a == null || b == null) return a == null && b == null
        if (a.length() != b.length()) return false
        for (key in a.keys()) {
            if (a.opt(key)?.toString() != b.opt(key)?.toString()) return false
        }
        return true
    }

    private fun rowMapsEqual(a: JSONArray?, b: JSONArray?): Boolean {
        if (a == null || b == null) return a == null && b == null
        if (a.length() != b.length()) return false
        val left = HashMap<String, String>()
        val right = HashMap<String, String>()
        for (i in 0 until a.length()) {
            val o = a.getJSONObject(i)
            left[o.getString("key")] = o.getString("hash")
        }
        for (i in 0 until b.length()) {
            val o = b.getJSONObject(i)
            right[o.getString("key")] = o.getString("hash")
        }
        return left == right
    }

    private fun fileMapsEqual(a: JSONArray?, b: JSONArray?): Boolean {
        if (a == null || b == null) return a == null && b == null
        if (a.length() != b.length()) return false
        val left = HashMap<String, String>()
        val right = HashMap<String, String>()
        for (i in 0 until a.length()) {
            val o = a.getJSONObject(i)
            left[o.getString("key")] = "${o.getLong("bytes")}:${o.getString("sha256")}"
        }
        for (i in 0 until b.length()) {
            val o = b.getJSONObject(i)
            right[o.getString("key")] = "${o.getLong("bytes")}:${o.getString("sha256")}"
        }
        return left == right
    }
}


/** Alias de leitura para os testes; o objeto real permanece em P101Inventory. */
val P101Run: P101Inventory.Run
    get() = P101Inventory.Run
