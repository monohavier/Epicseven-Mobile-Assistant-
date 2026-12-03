package com.aliothmoon.maafw.epiccoach

/**
 * Requires `requiredFrames` consecutive identical observations of a slot before committing it to [DraftState],
 * preventing single-frame animation flickers from triggering false picks or API calls.
 *
 * Slots manually edited by the user (`current.lockedSlots`) are never overwritten.
 */
class DraftStabilizer(
    private val requiredFrames: Int = 2,
) {
    private data class Streak(val code: String?, val count: Int)

    private val streaks = HashMap<SlotRef, Streak>()

    fun reset() {
        streaks.clear()
    }

    fun observe(frameHits: Map<SlotRef, String?>, current: DraftState): DraftState {
        var next = current
        for ((ref, rawCode) in frameHits) {
            if (ref in next.lockedSlots) continue
            val code = rawCode?.trim()?.lowercase()?.ifEmpty { null }
            if (code == null) {
                streaks.remove(ref)
                continue
            }
            val prev = streaks[ref]
            val count = if (prev != null && prev.code == code) prev.count + 1 else 1
            streaks[ref] = Streak(code, count)
            if (count >= requiredFrames && next.slotValue(ref) != code) {
                next = next.withSlot(ref, code, lock = false)
            }
        }
        return next
    }
}
