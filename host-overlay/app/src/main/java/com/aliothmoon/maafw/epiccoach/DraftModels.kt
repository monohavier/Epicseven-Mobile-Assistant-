package com.aliothmoon.maafw.epiccoach

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class HeroInfo(
    val code: String,
    val name: String = "",
    @SerialName("name_ko") val nameKo: String = "",
    /** How many stars; null where the site lists an entry without a rarity (two such on 2026-12-04). */
    val star: Int? = null,
    val role: String = "",
    val attribute: String = "",
    val icon: String = "",
) {
    val displayName: String get() = nameKo.ifBlank { name.ifBlank { code } }
}

@Serializable
data class ModelInfo(
    val key: String,
    val label: String = "",
    val group: String = "",
    val version: String = "latest",
    val available: Boolean = true,
    val elite: Boolean = false,
) {
    val displayLabel: String get() = label.ifBlank { key }
}

@Serializable
data class QuotaInfo(
    @SerialName("feature_key") val featureKey: String = "recommend",
    @SerialName("daily_limit") val dailyLimit: Int? = null,
    @SerialName("used_today") val usedToday: Int = 0,
    @SerialName("remaining_today") val remainingToday: Int? = null,
    @SerialName("is_limited") val isLimited: Boolean = false,
    @SerialName("quota_mode") val quotaMode: String = "",
)

@Serializable
data class BootstrapResponse(
    val heroCount: Int = 0,
    val heroes: List<HeroInfo> = emptyList(),
    @SerialName("available_models") val availableModels: List<ModelInfo> = emptyList(),
    @SerialName("recommend_quota") val recommendQuota: QuotaInfo? = null,
    @SerialName("effective_tier") val effectiveTier: String = "guest",
    @SerialName("can_use_all_models") val canUseAllModels: Boolean = false,
)

@Serializable
data class EmailLoginRequest(
    val email: String,
    val password: String,
)

@Serializable
data class UserInfo(
    val uid: String = "",
    val email: String = "",
    val name: String = "",
    val tier: String = "",
)

@Serializable
data class EmailLoginResponse(
    @SerialName("session_token") val sessionToken: String = "",
    val user: UserInfo? = null,
)

@Serializable
data class UserProfileResponse(
    val uid: String = "",
    val email: String = "",
    val name: String = "",
    @SerialName("effective_tier") val effectiveTier: String = "",
    val tier: String = "",
)

enum class DraftSlotKind {
    ALLY_PREBAN,
    ENEMY_PREBAN,
    ALLY_PICK,
    ENEMY_PICK,
    ALLY_FINAL_BAN,
    ENEMY_FINAL_BAN,
}

@Serializable
data class SlotRef(
    val kind: DraftSlotKind,
    val index: Int,
)

enum class DraftPhase {
    PREBAN,
    PICK,
    FINAL_BAN,
    COMPLETE,
}

data class DraftStepInfo(
    val phase: DraftPhase,
    val actor: String,
    val globalStep: Int?,
)

data class DraftState(
    val myFirstPick: Boolean = true,
    val allyPrebans: List<String?> = List(2) { null },
    val enemyPrebans: List<String?> = List(2) { null },
    val allyPicks: List<String?> = List(5) { null },
    val enemyPicks: List<String?> = List(5) { null },
    val allyFinalBan: String? = null,
    val enemyFinalBan: String? = null,
    val lockedSlots: Set<SlotRef> = emptySet(),
    val firstPickLocked: Boolean = false,
    /**
     * Pick slots the game has filled with a card whose hero is not entered yet. The card's picture is not the icon
     * the catalog has, so the reader only says that the row is taken; it counts as a pick for whose turn it is, and
     * nothing is asked of the site while there is one, since the answer would be for another draft.
     */
    val unknownPicks: Set<SlotRef> = emptySet(),
) {
    fun slotValue(ref: SlotRef): String? = when (ref.kind) {
        DraftSlotKind.ALLY_PREBAN -> allyPrebans.getOrNull(ref.index)
        DraftSlotKind.ENEMY_PREBAN -> enemyPrebans.getOrNull(ref.index)
        DraftSlotKind.ALLY_PICK -> allyPicks.getOrNull(ref.index)
        DraftSlotKind.ENEMY_PICK -> enemyPicks.getOrNull(ref.index)
        DraftSlotKind.ALLY_FINAL_BAN -> allyFinalBan
        DraftSlotKind.ENEMY_FINAL_BAN -> enemyFinalBan
    }

    fun isUnknownPick(ref: SlotRef): Boolean = ref in unknownPicks

    /** Notes that the slot [ref] holds a card whose hero is not known ([unknown]), or that it no longer does. */
    fun withUnknownPick(ref: SlotRef, unknown: Boolean): DraftState {
        if (ref.kind != DraftSlotKind.ALLY_PICK && ref.kind != DraftSlotKind.ENEMY_PICK) return this
        if (unknown && slotValue(ref) != null) return this
        val next = if (unknown) unknownPicks + ref else unknownPicks - ref
        return if (next == unknownPicks) this else copy(unknownPicks = next)
    }

    fun withSlot(ref: SlotRef, heroCode: String?, lock: Boolean): DraftState {
        val code = heroCode?.trim()?.lowercase()?.ifEmpty { null }
        val nextLocked = if (lock) lockedSlots + ref else lockedSlots
        return when (ref.kind) {
            DraftSlotKind.ALLY_PREBAN -> copy(
                allyPrebans = allyPrebans.replaceAt(ref.index, code),
                lockedSlots = nextLocked,
            )
            DraftSlotKind.ENEMY_PREBAN -> copy(
                enemyPrebans = enemyPrebans.replaceAt(ref.index, code),
                lockedSlots = nextLocked,
            )
            DraftSlotKind.ALLY_PICK -> copy(
                allyPicks = allyPicks.replaceAt(ref.index, code),
                lockedSlots = nextLocked,
                unknownPicks = unknownPicks - ref,
            )
            DraftSlotKind.ENEMY_PICK -> copy(
                enemyPicks = enemyPicks.replaceAt(ref.index, code),
                lockedSlots = nextLocked,
                unknownPicks = unknownPicks - ref,
            )
            DraftSlotKind.ALLY_FINAL_BAN -> copy(
                allyFinalBan = code,
                lockedSlots = nextLocked,
            )
            DraftSlotKind.ENEMY_FINAL_BAN -> copy(
                enemyFinalBan = code,
                lockedSlots = nextLocked,
            )
        }
    }

    fun unlockSlot(ref: SlotRef): DraftState = copy(lockedSlots = lockedSlots - ref)

    fun inferStep(): DraftStepInfo {
        val allyCount = allyPicks.count { !it.isNullOrBlank() } + unknownPicks.count { it.kind == DraftSlotKind.ALLY_PICK }
        val enemyCount = enemyPicks.count { !it.isNullOrBlank() } + unknownPicks.count { it.kind == DraftSlotKind.ENEMY_PICK }
        if (allyCount >= 5 && enemyCount >= 5) {
            return if (!allyFinalBan.isNullOrBlank() && !enemyFinalBan.isNullOrBlank()) {
                DraftStepInfo(DraftPhase.COMPLETE, "me", null)
            } else {
                DraftStepInfo(DraftPhase.FINAL_BAN, "me", null)
            }
        }
        val step = (allyCount + enemyCount + 1).coerceIn(1, 10)
        // Standard RTA 1-2-2-2-2-1 snake pick order: first-pick side acts on steps 1, 4, 5, 8, 9.
        val firstPickTurn = step in FIRST_PICK_STEPS
        val actor = if (firstPickTurn == myFirstPick) "me" else "enemy"
        return DraftStepInfo(DraftPhase.PICK, actor, step)
    }

    /**
     * Whose first pick this draft is, as the picks so far tell it. The order is 1-2-2-2-2-1 ([inferStep]): after the
     * first, fifth and ninth pick the side that picked first is one pick ahead, after the third and seventh one behind.
     * Null when they do not tell: no pick yet, an even number of them, or a difference that is not one.
     */
    fun inferredFirstPick(): Boolean? {
        val ally = allyPicks.count { !it.isNullOrBlank() } + unknownPicks.count { it.kind == DraftSlotKind.ALLY_PICK }
        val enemy = enemyPicks.count { !it.isNullOrBlank() } + unknownPicks.count { it.kind == DraftSlotKind.ENEMY_PICK }
        val total = ally + enemy
        if (total !in FIRST_PICK_TELLS || ally - enemy !in setOf(-1, 1)) return null
        return (ally > enemy) == (total % 4 == 1)
    }

    fun isWinProbabilityReady(): Boolean = DraftRequestBuilder.buildWinProbabilityRequest(this) != null

    fun signature(): String = buildString {
        append(if (myFirstPick) "FP|" else "SP|")
        append(allyPrebans.joinToString(",") { it.orEmpty() }).append('|')
        append(enemyPrebans.joinToString(",") { it.orEmpty() }).append('|')
        append(allyPicks.joinToString(",") { it.orEmpty() }).append('|')
        append(enemyPicks.joinToString(",") { it.orEmpty() }).append('|')
        append(allyFinalBan.orEmpty()).append('|')
        append(enemyFinalBan.orEmpty()).append('|')
        // A pick that became known is another draft, and so is one that turned out not to be taken
        unknownPicks.sortedWith(compareBy({ it.kind.ordinal }, { it.index })).joinToString(",") { "${it.kind}:${it.index}" }
            .takeIf { it.isNotEmpty() }
            ?.let { append(it) }
    }

    companion object {
        private val FIRST_PICK_STEPS = setOf(1, 4, 5, 8, 9)

        /** The numbers of picks after which the two sides' counts differ. */
        private val FIRST_PICK_TELLS = setOf(1, 3, 5, 7, 9)

        private fun List<String?>.replaceAt(index: Int, value: String?): List<String?> {
            if (index !in indices) return this
            return toMutableList().also { it[index] = value }
        }
    }
}

@Serializable
data class RecommendRequest(
    @SerialName("my_first_pick") val myFirstPick: Boolean,
    @SerialName("blue_picks") val bluePicks: List<String>,
    @SerialName("red_picks") val redPicks: List<String>,
    @SerialName("blue_bans") val blueBans: List<String>,
    @SerialName("red_bans") val redBans: List<String>,
    val phase: String,
    val actor: String,
    @SerialName("global_step") val globalStep: Int? = null,
    val k: Int = 5,
    @SerialName("model_key") val modelKey: String = "free",
    @SerialName("model_tier") val modelTier: String = "free",
    @SerialName("model_version") val modelVersion: String = "latest",
    @SerialName("feature_session_id") val featureSessionId: String? = null,
    @SerialName("warfare_rule_enabled") val warfareRuleEnabled: Boolean = false,
    @SerialName("warfare_rule_id") val warfareRuleId: Int = 0,
    @SerialName("warfare_rule_key") val warfareRuleKey: String = "unknown",
    @SerialName("preban_recommendation_enabled") val prebanRecommendationEnabled: Boolean = false,
    @SerialName("roster_mode") val rosterMode: String = "all",
    @SerialName("excluded_hero_ids") val excludedHeroIds: List<String> = emptyList(),
    @SerialName("unavailable_hero_ids") val unavailableHeroIds: List<String> = emptyList(),
)

@Serializable
data class RecommendedHero(
    val code: String = "",
    val score: Double = 0.0,
    val name: String = "",
    @SerialName("name_ko") val nameKo: String = "",
    val icon: String = "",
    @SerialName("roster_status") val rosterStatus: String = "",
)

@Serializable
data class RecommendResponse(
    val results: List<RecommendedHero> = emptyList(),
    val quota: QuotaInfo? = null,
)

@Serializable
data class WinProbabilityRequest(
    @SerialName("ally_team") val allyTeam: List<String>,
    @SerialName("enemy_team") val enemyTeam: List<String>,
    @SerialName("ally_pick_order") val allyPickOrder: List<String>,
    @SerialName("enemy_pick_order") val enemyPickOrder: List<String>,
    @SerialName("preban_ally") val prebanAlly: List<String>,
    @SerialName("preban_enemy") val prebanEnemy: List<String>,
    @SerialName("ban_by_ally") val banByAlly: String,
    @SerialName("ban_by_enemy") val banByEnemy: String,
    @SerialName("first_pick_side") val firstPickSide: String,
    @SerialName("warfare_rule_enabled") val warfareRuleEnabled: Boolean = false,
    @SerialName("warfare_rule_id") val warfareRuleId: Int = 0,
    @SerialName("warfare_rule_key") val warfareRuleKey: String = "unknown",
)

@Serializable
data class WinProbabilityResponse(
    val available: Boolean = false,
    @SerialName("estimated_win_probability") val estimatedWinProbability: Double? = null,
    @SerialName("opponent_win_probability") val opponentWinProbability: Double? = null,
    val confidence: String? = null,
    @SerialName("error_code") val errorCode: String? = null,
) {
    /** Normalized ally win probability in 0.0..1.0 regardless of whether backend returns 0..1 or 0..100. */
    val normalizedAllyProbability: Float?
        get() {
            val raw = estimatedWinProbability ?: return null
            if (!raw.isFinite()) return null
            return (if (raw > 1.0) raw / 100.0 else raw).toFloat().coerceIn(0f, 1f)
        }
}

object DraftRequestBuilder {

    fun resolveModelTier(modelKey: String): String {
        return when (val key = modelKey.trim().lowercase()) {
            "premium_elite" -> "premium_elite"
            "premium", "premium_latest", "supporter_plus", "old" -> "premium"
            "lab_access_top100", "lab_access", "balance" -> "lab_access_top100"
            "lab_default", "lab_default_latest" -> "lab_default"
            "lab_aggressive", "lab_aggressive_latest" -> "lab_aggressive"
            "lab_elite", "lab_pro_lite" -> "lab_elite"
            "lab_pro" -> "lab_pro"
            "vip", "vip_latest", "new", "test" -> "vip"
            "free", "standard", "basic", "default", "free_latest", "" -> "free"
            else -> key
        }
    }

    fun buildRecommendRequest(
        state: DraftState,
        modelKey: String = "free",
        rosterMode: String = "all",
        prebanRecommendationEnabled: Boolean = false,
        k: Int = 5,
    ): RecommendRequest {
        val stepInfo = state.inferStep()
        val apiPhase = if (stepInfo.phase == DraftPhase.FINAL_BAN) "ban" else "pick"
        val normalizedRoster = if (rosterMode in VALID_ROSTER_MODES) rosterMode else "all"
        val normalizedKey = modelKey.trim().ifEmpty { "free" }
        return RecommendRequest(
            myFirstPick = state.myFirstPick,
            bluePicks = state.allyPicks.filterNotNull().filter { it.isNotBlank() },
            redPicks = state.enemyPicks.filterNotNull().filter { it.isNotBlank() },
            blueBans = state.allyPrebans.filterNotNull().filter { it.isNotBlank() },
            redBans = state.enemyPrebans.filterNotNull().filter { it.isNotBlank() },
            phase = apiPhase,
            actor = stepInfo.actor,
            globalStep = if (apiPhase == "pick") stepInfo.globalStep else null,
            k = k.coerceIn(1, 20),
            modelKey = normalizedKey,
            modelTier = resolveModelTier(normalizedKey),
            modelVersion = "latest",
            prebanRecommendationEnabled = prebanRecommendationEnabled,
            rosterMode = normalizedRoster,
        )
    }

    fun buildWinProbabilityRequest(state: DraftState): WinProbabilityRequest? {
        val allyPrebans = state.allyPrebans.filterNotNull().filter { it.isNotBlank() }
        val enemyPrebans = state.enemyPrebans.filterNotNull().filter { it.isNotBlank() }
        val allyPicks = state.allyPicks.filterNotNull().filter { it.isNotBlank() }
        val enemyPicks = state.enemyPicks.filterNotNull().filter { it.isNotBlank() }
        val banByAlly = state.allyFinalBan?.trim().orEmpty()
        val banByEnemy = state.enemyFinalBan?.trim().orEmpty()
        if (allyPrebans.size != 2 || enemyPrebans.size != 2 || allyPicks.size != 5 || enemyPicks.size != 5) {
            return null
        }
        if (banByAlly.isEmpty() || banByEnemy.isEmpty()) return null
        if (banByEnemy !in allyPicks || banByAlly !in enemyPicks) return null
        val allyTeam = allyPicks.filter { it != banByEnemy }
        val enemyTeam = enemyPicks.filter { it != banByAlly }
        if (allyTeam.size != 4 || enemyTeam.size != 4) return null
        return WinProbabilityRequest(
            allyTeam = allyTeam,
            enemyTeam = enemyTeam,
            allyPickOrder = allyPicks,
            enemyPickOrder = enemyPicks,
            prebanAlly = allyPrebans,
            prebanEnemy = enemyPrebans,
            banByAlly = banByAlly,
            banByEnemy = banByEnemy,
            firstPickSide = if (state.myFirstPick) "ally" else "enemy",
        )
    }

    private val VALID_ROSTER_MODES = setOf("all", "prioritize_owned", "owned_only")
}

object HangulSearch {
    private val CHOSUNG = charArrayOf(
        'ㄱ', 'ㄲ', 'ㄴ', 'ㄷ', 'ㄸ', 'ㄹ', 'ㅁ', 'ㅂ', 'ㅃ',
        'ㅅ', 'ㅆ', 'ㅇ', 'ㅈ', 'ㅉ', 'ㅊ', 'ㅋ', 'ㅌ', 'ㅍ', 'ㅎ',
    )

    fun extractChosung(text: String): String = buildString(text.length) {
        for (ch in text) {
            if (ch in '\uAC00'..'\uD7A3') {
                val index = (ch.code - 0xAC00) / (21 * 28)
                append(CHOSUNG[index])
            } else if (!ch.isWhitespace()) {
                append(ch.lowercaseChar())
            }
        }
    }

    fun matches(hero: HeroInfo, rawQuery: String): Boolean {
        val q = rawQuery.trim().lowercase()
        if (q.isEmpty()) return true
        val compactQuery = q.filterNot { it.isWhitespace() }
        if (hero.code.lowercase().contains(compactQuery)) return true
        if (hero.name.lowercase().contains(q)) return true
        if (hero.nameKo.lowercase().replace(" ", "").contains(compactQuery)) return true
        if (hero.nameKo.isNotBlank() && extractChosung(hero.nameKo).contains(compactQuery)) return true
        return false
    }
}
