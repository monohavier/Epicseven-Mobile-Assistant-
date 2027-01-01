package com.aliothmoon.maafw.gearopt

import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.StateFlow

/** v0.3.12: the agent's files of one judgment, in a folder of the project's root (`e7gear/`). The tab writes the
 *  request; the agent (agent/eabmobile/e7gear/runner.py) writes how far it got and a line a gear of results. */
interface GearJudgeFiles {
    /** Replaces the request. Throws when it cannot be written. */
    fun write(text: String)

    /** The request as it was last written; null when there is none. */
    fun request(): String?

    /** The agent's `progress.json`; null when it has not written one. */
    fun progress(): String?

    /** The agent's `results.jsonl`; null when it has not written one. */
    fun results(): String?
}

/** v0.3.12: what the tab needs of the host's run session to start, to watch and to stop the judgment's task. The
 *  session shows what it has to say itself (a toast, a list of what is wrong); [notices] lets the tab say it too.
 *  Nothing is asked before the judgment starts: what the host asks of a run is about the screen, which the judgment
 *  does not look at. What only the system can ask (a permission) is still asked, and answered where it stands. */
interface GearJudgeSession {
    /** The judgment's task is going on now. */
    val judging: StateFlow<Boolean>

    /** What keeps the judgment from starting — another task going on, the foreground mode, a project not loaded — in a
     *  sentence; null when nothing does. */
    val blocked: StateFlow<String?>

    /** What the session says aloud: a start that was refused or could not begin. */
    val notices: Flow<String>

    /** Starts the judgment's task for the request on disk, for the session to run as it runs any task. */
    fun start()

    /** Stops it. */
    fun stop()

    /** The tab stops waiting for the task (a start that was refused, a run that ended): what the session changed to
     *  start it may be put back. Not called while a question about the run may still be open. */
    fun settle()
}

class GearJudgeDoor(val files: GearJudgeFiles, val session: GearJudgeSession)
