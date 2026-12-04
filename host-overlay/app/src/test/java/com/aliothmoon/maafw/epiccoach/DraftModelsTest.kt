package com.aliothmoon.maafw.epiccoach

import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class DraftModelsTest {

    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    @Test
    fun `first pick snake order infers correct phase, actor, and global step`() {
        var state = DraftState(myFirstPick = true)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "me", 1), state.inferStep())

        // Step 1: ally 1st pick -> step 2 is enemy's 1st pick
        state = state.withSlot(SlotRef(DraftSlotKind.ALLY_PICK, 0), "c1001", lock = false)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "enemy", 2), state.inferStep())

        // Step 2: enemy 1st pick -> step 3 is enemy's 2nd pick
        state = state.withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, 0), "c1002", lock = false)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "enemy", 3), state.inferStep())

        // Step 3: enemy 2nd pick -> step 4 is ally's 2nd pick
        state = state.withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, 1), "c1003", lock = false)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "me", 4), state.inferStep())

        // Fill all 5 vs 5 picks -> final ban phase
        state = state
            .withSlot(SlotRef(DraftSlotKind.ALLY_PICK, 1), "c1004", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ALLY_PICK, 2), "c1005", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, 2), "c1006", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, 3), "c1007", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ALLY_PICK, 3), "c1008", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ALLY_PICK, 4), "c1009", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, 4), "c1010", lock = false)
        assertEquals(DraftStepInfo(DraftPhase.FINAL_BAN, "me", null), state.inferStep())

        // With both final bans set -> COMPLETE
        state = state
            .withSlot(SlotRef(DraftSlotKind.ALLY_FINAL_BAN, 0), "c1010", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_FINAL_BAN, 0), "c1009", lock = false)
        assertEquals(DraftStepInfo(DraftPhase.COMPLETE, "me", null), state.inferStep())
    }

    @Test
    fun `second pick snake order starts with enemy and switches to ally on step 2`() {
        var state = DraftState(myFirstPick = false)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "enemy", 1), state.inferStep())

        state = state.withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, 0), "c2001", lock = false)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "me", 2), state.inferStep())

        state = state.withSlot(SlotRef(DraftSlotKind.ALLY_PICK, 0), "c2002", lock = false)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "me", 3), state.inferStep())

        state = state.withSlot(SlotRef(DraftSlotKind.ALLY_PICK, 1), "c2003", lock = false)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "enemy", 4), state.inferStep())
    }

    @Test
    fun `an unknown pick counts for whose turn it is, keeps the site from being told a hero, and goes once it is entered`() {
        val ally0 = SlotRef(DraftSlotKind.ALLY_PICK, 0)
        val enemy0 = SlotRef(DraftSlotKind.ENEMY_PICK, 0)
        var state = DraftState(myFirstPick = true)

        state = state.withUnknownPick(ally0, true)
        assertEquals(setOf(ally0), state.unknownPicks)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "enemy", 2), state.inferStep())
        assertTrue(DraftRequestBuilder.buildRecommendRequest(state).bluePicks.isEmpty())
        assertNull(DraftRequestBuilder.buildWinProbabilityRequest(state))
        val withUnknown = state.signature()

        // Entering the hero makes the pick known, and that is another draft as far as the site is concerned
        state = state.withSlot(ally0, "c1001", lock = true)
        assertTrue(state.unknownPicks.isEmpty())
        assertEquals("c1001", state.slotValue(ally0))
        assertFalse(withUnknown == state.signature())

        // A slot that holds a hero is never noted as unknown; nor is a pre-ban
        assertSame(state, state.withUnknownPick(ally0, true))
        assertSame(state, state.withUnknownPick(SlotRef(DraftSlotKind.ALLY_PREBAN, 0), true))

        // Dropping one that was never noted is no change
        assertSame(state, state.withUnknownPick(enemy0, false))

        val taken = state.withUnknownPick(enemy0, true)
        assertEquals(setOf(enemy0), taken.unknownPicks)
        assertEquals(DraftStepInfo(DraftPhase.PICK, "enemy", 3), taken.inferStep())
        assertEquals(listOf("c1001"), DraftRequestBuilder.buildRecommendRequest(taken).bluePicks)
        assertTrue(DraftRequestBuilder.buildRecommendRequest(taken).redPicks.isEmpty())
        assertTrue(taken.withUnknownPick(enemy0, false).unknownPicks.isEmpty())
    }

    @Test
    fun `buildRecommendRequest emits exact epic7coach JSON schema`() {
        val state = DraftState(myFirstPick = true)
            .withSlot(SlotRef(DraftSlotKind.ALLY_PREBAN, 0), "c1100", lock = true)
            .withSlot(SlotRef(DraftSlotKind.ALLY_PREBAN, 1), "c1101", lock = true)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_PREBAN, 0), "c1102", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ALLY_PICK, 0), "c1001", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, 0), "c1002", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, 1), "c1003", lock = false)

        val req = DraftRequestBuilder.buildRecommendRequest(
            state = state,
            modelKey = "premium_latest",
            rosterMode = "prioritize_owned",
            prebanRecommendationEnabled = true,
            k = 5,
        )
        assertEquals(true, req.myFirstPick)
        assertEquals(listOf("c1001"), req.bluePicks)
        assertEquals(listOf("c1002", "c1003"), req.redPicks)
        assertEquals(listOf("c1100", "c1101"), req.blueBans)
        assertEquals(listOf("c1102"), req.redBans)
        assertEquals("pick", req.phase)
        assertEquals("me", req.actor)
        assertEquals(4, req.globalStep)
        assertEquals(5, req.k)
        assertEquals("premium_latest", req.modelKey)
        assertEquals("premium", req.modelTier)
        assertEquals("prioritize_owned", req.rosterMode)

        val encoded = json.encodeToString(req)
        assertTrue(encoded.contains("\"my_first_pick\":true"))
        assertTrue(encoded.contains("\"blue_picks\":[\"c1001\"]"))
        assertTrue(encoded.contains("\"red_picks\":[\"c1002\",\"c1003\"]"))
        assertTrue(encoded.contains("\"blue_bans\":[\"c1100\",\"c1101\"]"))
        assertTrue(encoded.contains("\"global_step\":4"))
    }

    @Test
    fun `buildWinProbabilityRequest requires complete draft and excludes banned heroes from 4-hero battle teams`() {
        var state = DraftState(myFirstPick = false)
            .withSlot(SlotRef(DraftSlotKind.ALLY_PREBAN, 0), "b1", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ALLY_PREBAN, 1), "b2", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_PREBAN, 0), "b3", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_PREBAN, 1), "b4", lock = false)
        listOf("a1", "a2", "a3", "a4", "a5").forEachIndexed { idx, code ->
            state = state.withSlot(SlotRef(DraftSlotKind.ALLY_PICK, idx), code, lock = false)
        }
        listOf("e1", "e2", "e3", "e4", "e5").forEachIndexed { idx, code ->
            state = state.withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, idx), code, lock = false)
        }
        assertNull(DraftRequestBuilder.buildWinProbabilityRequest(state))

        state = state
            .withSlot(SlotRef(DraftSlotKind.ALLY_FINAL_BAN, 0), "e3", lock = false)
            .withSlot(SlotRef(DraftSlotKind.ENEMY_FINAL_BAN, 0), "a2", lock = false)
        val req = DraftRequestBuilder.buildWinProbabilityRequest(state)
        assertNotNull(req)
        assertEquals(listOf("a1", "a3", "a4", "a5"), req!!.allyTeam)
        assertEquals(listOf("e1", "e2", "e4", "e5"), req.enemyTeam)
        assertEquals(listOf("a1", "a2", "a3", "a4", "a5"), req.allyPickOrder)
        assertEquals(listOf("e1", "e2", "e3", "e4", "e5"), req.enemyPickOrder)
        assertEquals("e3", req.banByAlly)
        assertEquals("a2", req.banByEnemy)
        assertEquals("enemy", req.firstPickSide)
    }

    @Test
    fun `hangul search matches full Korean, chosung, English, and hero code`() {
        val hero = HeroInfo(
            code = "c1144",
            name = "Abigail",
            nameKo = "아비게일",
            star = 5,
            role = "warrior",
            attribute = "fire",
            icon = "/images/c1144_s.png",
        )
        assertTrue(HangulSearch.matches(hero, ""))
        assertTrue(HangulSearch.matches(hero, "아비"))
        assertTrue(HangulSearch.matches(hero, "ㅇㅂㄱㅇ"))
        assertTrue(HangulSearch.matches(hero, "ㅇㅂ"))
        assertTrue(HangulSearch.matches(hero, "abig"))
        assertTrue(HangulSearch.matches(hero, "c1144"))
        assertFalse(HangulSearch.matches(hero, "세실리아"))
        assertFalse(HangulSearch.matches(hero, "ㅅㅅ"))
    }

    @Test
    fun `win probability request is null when a final ban is not among that team's five picks`() {
        val state = DraftState(
            allyPrebans = listOf("c1001", "c1002"),
            enemyPrebans = listOf("c1003", "c1004"),
            allyPicks = listOf("c2001", "c2002", "c2003", "c2004", "c2005"),
            enemyPicks = listOf("c3001", "c3002", "c3003", "c3004", "c3005"),
            allyFinalBan = "c3001",
            enemyFinalBan = "c9999", // not in allyPicks — must not silently drop c2005
        )
        assertNull(DraftRequestBuilder.buildWinProbabilityRequest(state))

        val valid = state.copy(enemyFinalBan = "c2005")
        val req = DraftRequestBuilder.buildWinProbabilityRequest(valid)
        assertNotNull(req)
        assertEquals(listOf("c2001", "c2002", "c2003", "c2004"), req!!.allyTeam)
        assertEquals(listOf("c3002", "c3003", "c3004", "c3005"), req.enemyTeam)
    }

    @Test
    fun `whose first pick it is follows from the picks by the 1-2-2-2-2-1 order, and from nothing else`() {
        fun after(ally: Int, enemy: Int): DraftState {
            var state = DraftState(myFirstPick = true)
            // A pick the screen shows that nobody has entered yet counts the same
            repeat(ally) { state = state.withUnknownPick(SlotRef(DraftSlotKind.ALLY_PICK, it), true) }
            repeat(enemy) { state = state.withSlot(SlotRef(DraftSlotKind.ENEMY_PICK, it), "e$it", lock = false) }
            return state
        }
        // After every step of a draft the ally side began: the answer once the two counts differ, none before
        val allyFirst = listOf(1 to 0, 1 to 1, 1 to 2, 2 to 2, 3 to 2, 3 to 3, 3 to 4, 4 to 4, 5 to 4, 5 to 5)
        for ((ally, enemy) in allyFirst) {
            val expected = if ((ally + enemy) % 2 == 1) true else null
            assertEquals("ally first, after $ally and $enemy picks", expected, after(ally, enemy).inferredFirstPick())
        }
        // The same steps of a draft the enemy side began
        val enemyFirst = listOf(0 to 1, 1 to 1, 2 to 1, 2 to 2, 2 to 3, 3 to 3, 4 to 3, 4 to 4, 4 to 5, 5 to 5)
        for ((ally, enemy) in enemyFirst) {
            val expected = if ((ally + enemy) % 2 == 1) false else null
            assertEquals("enemy first, after $ally and $enemy picks", expected, after(ally, enemy).inferredFirstPick())
        }
        // Nothing picked yet, and a difference that is not one
        assertNull(DraftState().inferredFirstPick())
        assertNull(after(2, 0).inferredFirstPick())
    }
}
