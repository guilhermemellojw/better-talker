package com.bettertalker.app.beta.update

import android.content.pm.ApplicationInfo
import android.os.Process
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.bettertalker.app.data.db.DbProvider
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * BETA-RELEASE/P10.2 — captura before/after do P8-7.
 *
 * Executar apenas no pacote release e em dispositivo dedicado. O método
 * captureBefore exige p101Seed=true; captureAfter nunca semeia.
 */
@RunWith(AndroidJUnit4::class)
class P101SnapshotTest {

    private val ctx = InstrumentationRegistry.getInstrumentation().targetContext

    @Test
    fun captureBefore() {
        P101Check.assertReleaseTarget(ctx)
        val runId = P101Run.runId()
        val salt = P101Run.salt(ctx)
        if (!P101Run.bool("p101Seed")) {
            throw IllegalArgumentException("captureBefore exige -e p101Seed true")
        }
        kotlinx.coroutines.runBlocking {
            P101UpdateFixture.seedIfAbsent(ctx)
            capture("before", runId, salt)
        }
    }

    @Test
    fun captureAfter() {
        P101Check.assertReleaseTarget(ctx)
        val runId = P101Run.runId()
        val salt = P101Run.salt(ctx)
        kotlinx.coroutines.runBlocking {
            P101UpdateFixture.requirePresent(ctx)
            capture("after", runId, salt)
        }
    }

    @Test
    fun cleanupSynthetic() {
        P101Check.assertReleaseTarget(ctx)
        if (!P101Run.bool("p101Cleanup")) {
            throw IllegalArgumentException("cleanupSynthetic exige -e p101Cleanup true")
        }
        kotlinx.coroutines.runBlocking {
            P101UpdateFixture.cleanupSynthetic(ctx)
        }
    }

    private fun capture(phase: String, runId: String, salt: ByteArray) {
        val db = DbProvider.get(ctx)
        val support = db.openHelper.writableDatabase
        val checkpoint = checkpointWithRetry(support)
        check(checkpoint[0] == 0L) {
            "WAL checkpoint ocupado (busy=${checkpoint[0]}); pare writers e repita"
        }
        val dataVersionBefore = P101Inventory.dataVersion(support)
        val inventory = P101Inventory.capture(support, ctx, phase, runId, salt)
        val dataVersionAfter = P101Inventory.dataVersion(support)
        assertEquals(
            "gravação concorrente durante o inventário",
            dataVersionBefore,
            dataVersionAfter,
        )

        val snapshot = P101Run.snapshot(ctx, phase)
        P101Inventory.vacuumInto(support, snapshot)
        val snapshotSha = P101Inventory.sha256File(snapshot)
        val snapshotBytes = snapshot.length()
        assertTrue("snapshot vazio", snapshotBytes > 0L)

        val snapshotInventory = P101Inventory.verifySnapshot(
            snapshot, ctx, phase, runId, salt,
        )
        val compare = P101Compare.compare(inventory, snapshotInventory)
        assertEquals(
            "snapshot inconsistente com o DB vivo: ${compare.optJSONArray("mismatches")}",
            "PASS",
            compare.getString("verdict"),
        )

        P101Inventory.writeJson(P101Run.inventory(ctx, phase), inventory)
        val manifest = JSONObject()
            .put("schema", P101Inventory.SNAPSHOT_MANIFEST_SCHEMA)
            .put("runId", runId)
            .put("phase", phase)
            .put("createdAt", utcNow())
            .put("app", inventory.getJSONObject("app"))
            .put("db", inventory.getJSONObject("db"))
            .put("snapshot", JSONObject()
                .put("file", snapshot.name)
                .put("bytes", snapshotBytes)
                .put("sha256", snapshotSha))
            .put("wal", JSONObject()
                .put("busy", checkpoint[0])
                .put("log", checkpoint[1])
                .put("checkpointed", checkpoint[2]))
            .put("inventorySha256", P101Inventory.sha256File(P101Run.inventory(ctx, phase)))
        P101Inventory.writeJson(P101Run.manifest(ctx, phase), manifest)
    }

    private fun checkpointWithRetry(
        db: androidx.sqlite.db.SupportSQLiteDatabase,
    ): LongArray {
        repeat(20) {
            val result = P101Inventory.checkpoint(db)
            if (result[0] == 0L) return result
            Thread.sleep(50)
        }
        return P101Inventory.checkpoint(db)
    }

    private fun utcNow(): String =
        SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US).apply {
            timeZone = java.util.TimeZone.getTimeZone("UTC")
        }.format(Date())
}

object P101Check {
    fun assertReleaseTarget(ctx: android.content.Context) {
        assertEquals("com.bettertalker.app", ctx.packageName)
        assertEquals(
            "instrumentação não está no UID do app",
            ctx.applicationInfo.uid,
            Process.myUid(),
        )
        assertTrue("UID de sistema/root não é permitido", Process.myUid() != 0)
        assertTrue(
            "alvo não é release (debuggable)",
            (ctx.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) == 0,
        )
        val info = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
        assertTrue("versão ausente", info.longVersionCode > 0L)
    }
}
