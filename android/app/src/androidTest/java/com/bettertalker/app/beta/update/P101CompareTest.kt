package com.bettertalker.app.beta.update

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith

/** BETA-RELEASE/P10.2 — comparação sanitizada before × after. */
@RunWith(AndroidJUnit4::class)
class P101CompareTest {

    private val ctx = InstrumentationRegistry.getInstrumentation().targetContext

    @Test
    fun compareBeforeAfter() {
        P101Check.assertReleaseTarget(ctx)
        val runId = P101Run.runId()
        val beforeFile = P101Run.inventory(ctx, "before")
        val afterFile = P101Run.inventory(ctx, "after")
        check(beforeFile.isFile) { "inventário before ausente: ${beforeFile.name}" }
        check(afterFile.isFile) { "inventário after ausente: ${afterFile.name}" }
        val result = P101Compare.compare(
            P101Inventory.readJson(beforeFile),
            P101Inventory.readJson(afterFile),
        )
        P101Inventory.writeJson(P101Run.compare(ctx), result)
        assertEquals(
            "update não preservou os dados: ${result.optJSONArray("mismatches")}",
            "PASS",
            result.getString("verdict"),
        )
    }

    @Test
    fun compareRestore() {
        P101Check.assertReleaseTarget(ctx)
        val runId = P101Run.runId()
        val before = P101Run.inventory(ctx, "before")
        val restore = java.io.File(P101Run.dir(ctx), "restore-inventory.json")
        check(before.isFile) { "inventário before ausente" }
        check(restore.isFile) { "inventário restore ausente" }
        val result = P101Compare.compare(
            P101Inventory.readJson(before),
            P101Inventory.readJson(restore),
        )
        P101Inventory.writeJson(P101Run.compare(ctx, "restore-compare.json"), result)
        assertEquals(
            "restauração não reproduziu o inventário: ${result.optJSONArray("mismatches")}",
            "PASS",
            result.getString("verdict"),
        )
    }
}
