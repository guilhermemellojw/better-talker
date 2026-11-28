package com.bettertalker.app.beta.update

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.bettertalker.app.data.db.DbProvider
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * BETA-RELEASE/P10.2 — ensaio de recuperação exclusivamente sintético.
 *
 * Destrutivo por definição: exige p101Restore=true e o SHA-256 do snapshot
 * before. Sem esses dois argumentos, aborta antes de tocar no DB.
 */
@RunWith(AndroidJUnit4::class)
class P101RestoreTest {

    private val ctx = InstrumentationRegistry.getInstrumentation().targetContext

    @Test
    fun restoreBefore() {
        P101Check.assertReleaseTarget(ctx)
        if (!P101Run.bool("p101Restore")) {
            throw IllegalArgumentException("restoreBefore exige -e p101Restore true")
        }
        val runId = P101Run.runId()
        val salt = P101Run.salt(ctx)
        val confirm = P101Run.requireArg("p101ConfirmSha256")
        check(confirm.matches(Regex("[0-9a-fA-F]{64}"))) {
            "p101ConfirmSha256 inválido"
        }
        val snapshot = P101Run.snapshot(ctx, "before")
        check(snapshot.isFile) { "snapshot before ausente" }
        val actual = P101Inventory.sha256File(snapshot)
        assertEquals("SHA do snapshot não confere", confirm.lowercase(), actual.lowercase())

        // Verifica o snapshot antes de substituir qualquer arquivo.
        val beforeFile = P101Run.inventory(ctx, "before")
        check(beforeFile.isFile) { "inventário before ausente" }
        val before = P101Inventory.readJson(beforeFile)
        val snapshotInventory = P101Inventory.verifySnapshot(snapshot, ctx, "before", runId, salt)
        assertEquals(
            "snapshot before não corresponde ao inventário",
            "PASS",
            P101Compare.compare(before, snapshotInventory).getString("verdict"),
        )

        val dbPath = ctx.getDatabasePath("better-talker.db")
        dbPath.parentFile?.mkdirs()
        snapshot.inputStream().use { input ->
            dbPath.outputStream().use { output -> input.copyTo(output) }
        }
        // WAL/SHM antigos nunca podem sobreviver ao DB restaurado.
        File(dbPath.path + "-wal").delete()
        File(dbPath.path + "-shm").delete()
        File(dbPath.path + "-journal").delete()
        assertTrue("DB restaurado ausente", dbPath.isFile)

        // Abre depois da cópia; o onOpen do Room roda normalmente.
        val db = DbProvider.get(ctx)
        val restored = P101Inventory.capture(
            db.openHelper.readableDatabase, ctx, "restore", runId, salt,
        )
        P101Inventory.writeJson(File(P101Run.dir(ctx), "restore-inventory.json"), restored)
        val result = P101Compare.compare(before, restored)
        P101Inventory.writeJson(P101Run.compare(ctx, "restore-compare.json"), result)
        assertEquals(
            "restauração não reproduziu o inventário: ${result.optJSONArray("mismatches")}",
            "PASS",
            result.getString("verdict"),
        )
    }
}
