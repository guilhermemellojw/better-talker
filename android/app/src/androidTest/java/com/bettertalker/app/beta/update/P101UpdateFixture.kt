package com.bettertalker.app.beta.update

import android.content.Context
import android.util.Base64
import androidx.test.platform.app.InstrumentationRegistry
import com.bettertalker.app.data.copilot.DeliveryProvenance
import com.bettertalker.app.data.copilot.DecisionKind
import com.bettertalker.app.data.copilot.DecisionScope
import com.bettertalker.app.data.copilot.DecisionSource
import com.bettertalker.app.data.copilot.DecisionState
import com.bettertalker.app.data.copilot.ApplicationState
import com.bettertalker.app.data.copilot.SectionLink
import com.bettertalker.app.data.db.AppDatabase
import com.bettertalker.app.data.db.AttachmentEntity
import com.bettertalker.app.data.db.ChatEntity
import com.bettertalker.app.data.db.DbProvider
import com.bettertalker.app.data.db.DecisionEntity
import com.bettertalker.app.data.db.FolderEntity
import com.bettertalker.app.data.db.ImageBackupEntity
import com.bettertalker.app.data.db.NoteEntity
import com.bettertalker.app.data.db.NoteImageEntity
import com.bettertalker.app.data.db.OutlineEntity
import com.bettertalker.app.data.db.PassageEntity
import com.bettertalker.app.data.db.PublicationUnitEntity
import com.bettertalker.app.data.db.S34OutlineEntity
import com.bettertalker.app.data.db.S34ReferenceEntity
import com.bettertalker.app.data.db.S34SectionEntity
import com.bettertalker.app.data.db.S34SubsectionEntity
import com.bettertalker.app.data.db.SpeechSectionEntity
import com.bettertalker.app.data.db.SubPointEntity
import com.bettertalker.app.data.db.TombstoneEntity
import com.bettertalker.app.data.util.ChatCodec
import java.io.File
import kotlinx.coroutines.runBlocking

/**
 * BETA-RELEASE/P10.2 — fixture sintética do update.
 *
 * Usa o DB REAL do app (targetContext), nunca in-memory. Antes de qualquer
 * escrita, aborta se houver dados que não sejam o demo conhecido do primeiro
 * boot ou o próprio conjunto P101. Nunca apaga dados do usuário.
 */
object P101UpdateFixture {

    const val NOTE_ID = "p101-note-1"
    const val NOTE_TRASHED_ID = "p101-note-2"
    const val FOLDER_ID = "p101-folder"
    const val SECTION_INTRO = "p101-sec-intro"
    const val SECTION_BODY = "p101-sec-body"
    const val SECTION_CONCLUSION = "p101-sec-conclusion"
    const val SUB_1 = "p101-sub-1"
    const val SUB_2 = "p101-sub-2"
    const val ATTACHMENT_ID = "p101-attach-1"
    const val ATTACHMENT_FAILED_ID = "p101-attach-failed"
    const val ATTACHMENT_FILE = "p101-attachment.txt"
    const val IMAGE_NOTE_ID = "p101-img-note"
    const val IMAGE_SECTION_ID = "p101-img-section"
    const val IMAGE_FILE_NOTE = "p101-img-note.png"
    const val IMAGE_FILE_SECTION = "p101-img-section.png"
    const val CHAT_VALID = "p101-chat-valid"
    const val CHAT_REJECTED = "p101-chat-rejected"
    const val CHAT_INVALID = "p101-chat-invalid"
    const val CHAT_INACTIVE = "p101-chat-inactive"
    const val OUTLINE_ID = "p101-outline"
    const val S34_OUTLINE = "p101-s34-outline"
    const val S34_SECTION = "p101-s34-section"
    const val S34_SUBSECTION = "p101-s34-subsection"
    const val S34_REFERENCE = "p101-s34-reference"
    const val DECISION_ACTIVE = "p101-decision-active"
    const val DECISION_SUPERSEDED = "p101-decision-superseded"
    const val DECISION_REMOVED = "p101-decision-removed"
    const val DECISION_ORPHAN = "p101-decision-orphan"

    const val T0 = 1_700_000_000_000L
    private const val DEMO_TITLE = "Meu primeiro discurso"
    private val DEMO_FOLDERS = setOf("Discursos", "Ideias", "Rascunhos")

    private val PNG_1X1 = Base64.decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
        Base64.NO_WRAP,
    )

    suspend fun seedIfAbsent(
        ctx: Context = InstrumentationRegistry.getInstrumentation().targetContext,
    ) {
        val db = DbProvider.get(ctx)
        awaitInitialDemo(db)
        requireSyntheticOnly(db)
        if (hasP101(db)) {
            if (hasExpectedBaseline(db)) return
            cleanupSynthetic(ctx, db)
        }
        seed(ctx, db)
    }

    suspend fun requirePresent(
        ctx: Context = InstrumentationRegistry.getInstrumentation().targetContext,
    ) {
        val db = DbProvider.get(ctx)
        requireSyntheticOnly(db)
        check(hasExpectedBaseline(db)) {
            "baseline P101 ausente/parcial; rode captureBefore com p101Seed=true"
        }
    }

    suspend fun cleanupSynthetic(
        ctx: Context = InstrumentationRegistry.getInstrumentation().targetContext,
        db: AppDatabase = DbProvider.get(ctx),
    ) {
        val raw = db.openHelper.writableDatabase
        // Filhos primeiro; nunca toca em IDs fora de p101-*.
        raw.execSQL("DELETE FROM image_backups WHERE imageId LIKE 'p101-%'")
        raw.execSQL("DELETE FROM note_images WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM decision_records WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM chat_messages WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM sub_points WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM speech_sections WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM publication_units WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM passages WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM s34_references WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM s34_subsections WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM s34_sections WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM s34_outlines WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM outlines WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM attachments WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM tombstones WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM notes WHERE id LIKE 'p101-%'")
        raw.execSQL("DELETE FROM folders WHERE id LIKE 'p101-%'")
        file(ctx, "publicacoes/$ATTACHMENT_FILE", "").delete()
        File(ctx.filesDir, "images/$NOTE_ID").deleteRecursively()
        File(ctx.filesDir, "images/$NOTE_TRASHED_ID").deleteRecursively()
    }

    private suspend fun seed(ctx: Context, db: AppDatabase) {
        val attachFile = file(ctx, "publicacoes/$ATTACHMENT_FILE", "P101-SYNTH anexo\n")
        val attachHash = P101Inventory.sha256Hex(attachFile.readBytes())
        val imageDir = File(ctx.filesDir, "images/$NOTE_ID").apply { mkdirs() }
        val imageNote = File(imageDir, IMAGE_FILE_NOTE).apply { writeBytes(PNG_1X1) }
        val imageSection = File(imageDir, IMAGE_FILE_SECTION).apply { writeBytes(PNG_1X1) }

        db.folderDao().upsert(FolderEntity(FOLDER_ID, "P101-SYNTH Pasta", 0xFF112233L, T0))
        db.noteDao().upsert(
            NoteEntity(
                id = NOTE_ID,
                title = "P101-SYNTH nota principal",
                mdText = "# P101-SYNTH\n\nTexto sintético com acentuação: ação, coração, João 17:17.",
                plainText = "P101-SYNTH texto sintético com acentuação.",
                folderId = FOLDER_ID,
                colorArgb = 0xFF445566L,
                pinned = true,
                trashed = false,
                createdAt = T0,
                updatedAt = T0 + 10,
                richHtml = "<p>P101-SYNTH <b>rich</b> &amp; acentuação</p>",
                discourseType = "S34_DISCOURSE",
                lastSyncedAt = 0L,
            ),
        )
        db.noteDao().upsert(
            NoteEntity(
                id = NOTE_TRASHED_ID,
                title = "P101-SYNTH nota na lixeira",
                mdText = "P101-SYNTH lixeira",
                plainText = "P101-SYNTH lixeira",
                folderId = null,
                colorArgb = 0L,
                pinned = false,
                trashed = true,
                createdAt = T0 + 1,
                updatedAt = T0 + 2,
                richHtml = "",
                discourseType = "MINISTRY_TALK",
                lastSyncedAt = 0L,
            ),
        )

        db.speechSectionDao().upsertAll(
            listOf(
                section(
                    SECTION_INTRO, 0, "INTRO", "P101-SYNTH introdução",
                    "<p>P101-SYNTH intro</p>", bible = "[\"João 17:17\"]",
                ),
                section(
                    SECTION_BODY, 1, "BODY", "P101-SYNTH corpo",
                    "<p>P101-SYNTH corpo</p>", bible = "[\"João 17:17\"]",
                ),
                section(
                    SECTION_CONCLUSION, 2, "CONCLUSION", "P101-SYNTH conclusão",
                    "<p>P101-SYNTH conclusão</p>", bible = "[]",
                ),
            ),
        )
        db.subPointDao().upsertAll(
            listOf(
                SubPointEntity(
                    id = SUB_1, sectionId = SECTION_BODY, order = 0,
                    outlineText = "P101-SYNTH sub 1",
                    bibleRefsJson = "[\"João 17:17\"]",
                    publicationRefsJson = "[]",
                    instruction = "P101-SYNTH instrução",
                    developedHtml = "<p>P101-SYNTH sub 1</p>",
                    createdAt = T0, updatedAt = T0,
                ),
                SubPointEntity(
                    id = SUB_2, sectionId = SECTION_BODY, order = 1,
                    outlineText = "P101-SYNTH sub 2",
                    bibleRefsJson = "[]",
                    publicationRefsJson = "[\"p101-pub\"]",
                    instruction = null,
                    developedHtml = "<p>P101-SYNTH sub 2</p>",
                    createdAt = T0, updatedAt = T0,
                ),
            ),
        )

        db.attachmentDao().upsert(
            AttachmentEntity(
                id = ATTACHMENT_ID, noteId = NOTE_ID, fileName = ATTACHMENT_FILE,
                kind = "txt", sizeBytes = attachFile.length(), appPath = attachFile.absolutePath,
                indexed = true, addedAt = T0, baseSlot = null, status = "ready",
                error = null, downloadId = -1L, sourceUrl = "https://example.invalid/p101",
                sourceType = "content", symbol = "p101", sha256 = attachHash,
            ),
        )
        db.attachmentDao().upsert(
            AttachmentEntity(
                id = ATTACHMENT_FAILED_ID, noteId = NOTE_TRASHED_ID,
                fileName = "p101-missing.txt", kind = "txt", sizeBytes = 0L,
                appPath = "", indexed = false, addedAt = T0 + 1, baseSlot = null,
                status = "failed", error = "P101-SYNTH placeholder", downloadId = -1L,
                sourceUrl = null, sourceType = "content", symbol = null, sha256 = null,
            ),
        )

        db.passageDao().insertAll(
            listOf(
                PassageEntity(
                    id = "p101-passage-1", attachmentId = ATTACHMENT_ID,
                    text = "P101-SYNTH passagem um", normalized = "p101-synth passagem um",
                    section = "P101", ref = "p101:1", page = 1, paragraph = 1, ord = 0,
                    trainingCategory = "content",
                ),
                PassageEntity(
                    id = "p101-passage-2", attachmentId = ATTACHMENT_ID,
                    text = "P101-SYNTH passagem dois", normalized = "p101-synth passagem dois",
                    section = "P101", ref = "p101:2", page = 2, paragraph = 2, ord = 1,
                    trainingCategory = null,
                ),
            ),
        )
        db.publicationUnitDao().insertAll(
            listOf(
                PublicationUnitEntity(
                    id = "p101-pu-1", attachmentId = ATTACHMENT_ID, parentId = null,
                    kind = "SECTION", number = "1", title = "P101-SYNTH unidade",
                    canonicalKey = "p101:unit:1", ord = 0, startOrd = 0, endOrd = 1,
                    startPage = 1, endPage = 2,
                ),
            ),
        )

        db.noteImageDao().upsert(
            NoteImageEntity(
                id = IMAGE_NOTE_ID, noteId = NOTE_ID, sectionId = null,
                path = imageNote.absolutePath, mime = "image/png",
                caption = "P101-SYNTH imagem da nota", kind = "illustration",
                order = 0, addedAt = T0,
            ),
        )
        db.noteImageDao().upsert(
            NoteImageEntity(
                id = IMAGE_SECTION_ID, noteId = NOTE_ID, sectionId = SECTION_BODY,
                path = imageSection.absolutePath, mime = "image/png",
                caption = "P101-SYNTH imagem da seção", kind = "chart",
                order = 1, addedAt = T0 + 1,
            ),
        )
        db.imageBackupDao().upsert(
            ImageBackupEntity(
                imageId = IMAGE_NOTE_ID, state = "uploaded",
                cloudPath = "users/p101-uid/images/$NOTE_ID/$IMAGE_NOTE_ID.png",
                sizeBytes = imageNote.length(), sha256 = P101Inventory.sha256Hex(imageNote.readBytes()),
                uploadedAt = T0 + 10, error = null, attempts = 1, updatedAt = T0 + 10,
                uid = "p101-uid",
            ),
        )
        db.imageBackupDao().upsert(
            ImageBackupEntity(
                imageId = IMAGE_SECTION_ID, state = "pending", cloudPath = null,
                sizeBytes = imageSection.length(),
                sha256 = P101Inventory.sha256Hex(imageSection.readBytes()),
                uploadedAt = null, error = null, attempts = 0, updatedAt = T0 + 2,
                uid = null,
            ),
        )
        db.imageBackupDao().upsert(
            ImageBackupEntity(
                imageId = "p101-img-deleted", state = "deleted", cloudPath = null,
                sizeBytes = 0L, sha256 = null, uploadedAt = null, error = null,
                attempts = 0, updatedAt = T0 + 3, uid = "p101-uid",
            ),
        )

        db.outlineDao().upsert(
            OutlineEntity(
                id = OUTLINE_ID, noteId = NOTE_ID, fileName = "p101-s34.docx",
                title = "P101-SYNTH esboço", totalMinutes = 5,
                sectionsJson = "[]", refsJson = "[]", createdAt = T0, updatedAt = T0,
            ),
        )
        db.s34Dao().putOutline(
            S34OutlineEntity(
                id = S34_OUTLINE, sourceAttachmentId = ATTACHMENT_ID, symbol = "p101",
                title = "P101-SYNTH S34", objective = null, headerLinesJson = "[]",
                createdAt = T0, updatedAt = T0, parserVersion = 1,
            ),
        )
        db.s34Dao().putSections(
            listOf(
                S34SectionEntity(
                    id = S34_SECTION, outlineId = S34_OUTLINE, order = 0,
                    title = "P101-SYNTH seção S34", content = "P101-SYNTH conteúdo",
                    minutes = 5, sourceLine = 1,
                ),
            ),
        )
        db.s34Dao().putSubsections(
            listOf(
                S34SubsectionEntity(
                    id = S34_SUBSECTION, sectionId = S34_SECTION, order = 0,
                    content = "P101-SYNTH subseção S34", sourceLine = 2,
                ),
            ),
        )
        db.s34Dao().putReferences(
            listOf(
                S34ReferenceEntity(
                    id = S34_REFERENCE, outlineId = S34_OUTLINE, sectionId = S34_SECTION,
                    subsectionId = S34_SUBSECTION, order = 0, type = "PUBLICATION",
                    rawText = "P101-SYNTH ref", normalizedReference = "p101 ref",
                    sourceLine = 3, book = null, bookNorm = null, chapter = null,
                    verse = null, pubKind = "MAGAZINE", pubKey = "p101",
                    pubLabel = "P101-SYNTH publicação", editionKey = "p101|2026|1",
                ),
            ),
        )

        val valid = DeliveryProvenance.newForMessage(
            messageId = CHAT_VALID, turnId = "p101-turn", noteId = NOTE_ID,
            scopeId = SECTION_BODY, targetKey = "SECTION:$SECTION_BODY",
            corpus = listOf("P101-SYNTH corpus um", "P101-SYNTH corpus dois"),
            questionRefs = listOf("P101-SYNTH pergunta"),
            content = "P101-SYNTH resposta válida", boundAt = T0,
        )
        val rejected = valid.copy(
            messageId = CHAT_REJECTED, rejected = true,
            sourceMessageId = CHAT_VALID, contentSha256 = P101Inventory.sha256Hex("P101-SYNTH rejeitada"),
        )
        db.chatDao().put(chat(CHAT_VALID, "P101-SYNTH pergunta", valid, true))
        db.chatDao().put(chat(CHAT_REJECTED, "P101-SYNTH rejeitada", rejected, true))
        db.chatDao().put(
            ChatEntity(
                id = CHAT_INVALID, noteId = NOTE_ID, fromMe = false, kind = "text",
                payload = ChatCodec.escMap(
                    mapOf(
                        "text" to "P101-SYNTH inválida",
                        DeliveryProvenance.KEY to "{\"schema\":\"P101-BAD\"}",
                        DeliveryProvenance.KEY_SHA256 to "0".repeat(64),
                    ),
                ),
                createdAt = T0 + 3, sectionId = null, isActive = true,
            ),
        )
        db.chatDao().put(
            ChatEntity(
                id = CHAT_INACTIVE, noteId = NOTE_ID, fromMe = true, kind = "ideas",
                payload = ChatCodec.escMap(mapOf("text" to "P101-SYNTH inativa")),
                createdAt = T0 + 4, sectionId = SECTION_INTRO, isActive = false,
            ),
        )

        db.decisionDao().upsertAll(
            listOf(
                decision(
                    id = DECISION_ACTIVE, state = DecisionState.ACTIVE,
                    sectionId = SECTION_BODY, original = SECTION_BODY,
                    kind = DecisionKind.CONFIRMED, application = ApplicationState.APPLIED,
                    text = "P101-SYNTH decisão ativa",
                ),
                decision(
                    id = DECISION_SUPERSEDED, state = DecisionState.SUPERSEDED,
                    sectionId = SECTION_BODY, original = SECTION_BODY,
                    kind = DecisionKind.PREFERENCE, application = ApplicationState.NOT_APPLIED,
                    text = "P101-SYNTH decisão substituída",
                ),
                decision(
                    id = DECISION_REMOVED, state = DecisionState.REMOVED,
                    sectionId = SECTION_CONCLUSION, original = SECTION_CONCLUSION,
                    kind = DecisionKind.REJECTED, application = ApplicationState.STALE,
                    text = "P101-SYNTH decisão removida", removedAt = T0 + 5,
                ),
                decision(
                    id = DECISION_ORPHAN, state = DecisionState.RESOLVED,
                    sectionId = "p101-missing-section", original = "p101-missing-section",
                    kind = DecisionKind.OPEN, application = ApplicationState.NOT_APPLIED,
                    text = "P101-SYNTH decisão órfã lógica",
                    link = SectionLink.ORPHANED,
                ),
            ),
        )

        db.tombstoneDao().put(TombstoneEntity("p101-tomb-note", "note", T0))
        db.tombstoneDao().put(TombstoneEntity("p101-tomb-folder", "folder", T0))
        db.tombstoneDao().put(TombstoneEntity("p101-tomb-image", "noteImage", T0))
    }

    private fun section(
        id: String,
        order: Int,
        role: String,
        title: String,
        html: String,
        bible: String,
    ) = SpeechSectionEntity(
        id = id, noteId = NOTE_ID, order = order, role = role, title = title,
        minutes = 5, contentHtml = html, bibleRefsJson = bible,
        publicationRefsJson = "[]", methodPrinciple = "P101-SYNTH princípio",
        objective = "P101-SYNTH objetivo", agreedApproach = "P101-SYNTH abordagem",
        approvedAt = T0 + 1, tribunaJson = "{\"p101\":true}",
        createdAt = T0, updatedAt = T0,
    )

    private fun chat(
        id: String,
        text: String,
        provenance: DeliveryProvenance,
        active: Boolean,
    ) = ChatEntity(
        id = id, noteId = NOTE_ID, fromMe = false, kind = "text",
        payload = ChatCodec.escMap(
            buildMap {
                put("text", text)
                putAll(provenance.toPayload())
            },
        ),
        createdAt = T0 + (if (id == CHAT_VALID) 1 else 2),
        sectionId = if (id == CHAT_VALID) SECTION_BODY else null,
        isActive = active,
    )

    private fun decision(
        id: String,
        state: DecisionState,
        sectionId: String,
        original: String,
        kind: DecisionKind,
        application: ApplicationState,
        text: String,
        link: SectionLink = SectionLink.VALID,
        removedAt: Long? = null,
    ) = DecisionEntity(
        id = id, noteId = NOTE_ID, scope = DecisionScope.SECTION.name,
        kind = kind.name, decisionState = state.name, sectionLink = link.name,
        applicationState = application.name, text = text,
        source = DecisionSource.EXPLICIT_USER.name,
        sectionId = sectionId, originalSectionId = original,
        candidateSectionId = null,
        sectionTitleSnapshot = "P101-SYNTH título",
        sectionRoleSnapshot = "BODY",
        sectionOrderSnapshot = 1,
        sectionContentHashSnapshot = "p101-hash-section",
        originalSectionTitleSnapshot = "P101-SYNTH título original",
        originalSectionRoleSnapshot = "BODY",
        originalSectionOrderSnapshot = 0,
        originalSectionContentHashSnapshot = "p101-hash-original",
        subjectKey = "p101-subject",
        sourceMessageId = CHAT_VALID,
        sourceProposalId = "p101-proposal",
        supersedesId = if (state == DecisionState.SUPERSEDED) DECISION_ACTIVE else null,
        appliedAt = if (application == ApplicationState.APPLIED) T0 + 2 else null,
        appliedHash = if (application == ApplicationState.APPLIED) "p101-applied" else null,
        createdAt = T0, updatedAt = T0 + 2, removedAt = removedAt,
    )

    private fun file(ctx: Context, relative: String, content: String): File {
        val file = File(ctx.filesDir, relative)
        file.parentFile?.mkdirs()
        if (content.isNotEmpty()) file.writeText(content, Charsets.UTF_8)
        return file
    }

    private suspend fun awaitInitialDemo(db: AppDatabase) {
        // O demo do onCreate roda em coroutine; espera no máximo ~2s sem
        // escrever nada. Em DB já inicializado, retorna no primeiro ciclo.
        repeat(40) {
            if (db.folderDao().all().isNotEmpty()) return
            Thread.sleep(50)
        }
    }

    private fun requireSyntheticOnly(db: AppDatabase) {
        val raw = db.openHelper.readableDatabase
        val demoNotes = mutableListOf<String>()
        raw.query("SELECT id,title FROM notes").use { c ->
            while (c.moveToNext()) {
                val id = c.getString(0) ?: ""
                val title = c.getString(1) ?: ""
                if (!id.startsWith("p101-")) demoNotes.add(title)
            }
        }
        check(demoNotes.all { it == DEMO_TITLE }) {
            "DB contém nota não sintética; use dispositivo dedicado ou limpe apenas o teste"
        }
        raw.query("SELECT name FROM folders").use { c ->
            while (c.moveToNext()) {
                val name = c.getString(0) ?: ""
                check(name in DEMO_FOLDERS || name.startsWith("P101-SYNTH")) {
                    "DB contém pasta não sintética: $name"
                }
            }
        }
        for (spec in P101Inventory.TABLES) {
            if (spec.tier == "T0" || spec.name == "notes" || spec.name == "folders") continue
            val foreign = raw.query(
                "SELECT COUNT(*) FROM `${spec.name}` WHERE `${spec.pk}` NOT LIKE 'p101-%'",
            ).use { c -> if (c.moveToFirst()) c.getInt(0) else 0 }
            check(foreign == 0) {
                "DB contém dados não sintéticos em ${spec.name}; abortando"
            }
        }
    }

    private suspend fun hasP101(db: AppDatabase): Boolean =
        db.noteDao().get(NOTE_ID) != null

    private suspend fun hasExpectedBaseline(db: AppDatabase): Boolean {
        if (db.noteDao().get(NOTE_ID) == null) return false
        if (db.noteDao().get(NOTE_TRASHED_ID) == null) return false
        if (db.speechSectionDao().get(SECTION_BODY) == null) return false
        if (db.subPointDao().get(SUB_1) == null) return false
        if (db.attachmentDao().get(ATTACHMENT_ID) == null) return false
        if (db.noteImageDao().get(IMAGE_NOTE_ID) == null) return false
        if (db.chatDao().get(CHAT_VALID) == null) return false
        if (db.decisionDao().get(DECISION_ACTIVE) == null) return false
        return true
    }
}
