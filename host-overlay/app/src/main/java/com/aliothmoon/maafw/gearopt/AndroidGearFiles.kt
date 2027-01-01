package com.aliothmoon.maafw.gearopt

import android.content.Context
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.InputStream

/** [GearFiles] on the phone: the app's own files under `files/gearopt/`, written whole (a new file made beside the
 *  old one and renamed over it in one step, so that a run cut in the middle leaves the old one as it was), and the
 *  places the user picks through the system's file picker. */
class AndroidGearFiles(private val context: Context) : GearFiles {
    private val directory: File get() = File(context.filesDir, "gearopt")

    override fun read(name: String): String? {
        val file = File(directory, name)
        return if (file.isFile) file.readText(Charsets.UTF_8) else null
    }

    // one write at a time: two that overlap would make the directory, and put their file in place, against each other
    @Synchronized
    override fun write(name: String, text: String) = writeWhole(directory, name, text)

    override fun readPicked(uri: String): String =
        context.contentResolver.openInputStream(android.net.Uri.parse(uri))?.use { readWhole(it) }
            ?: throw IOException("cannot open $uri")

    override fun writePicked(uri: String, text: String) {
        val target = context.contentResolver.openOutputStream(android.net.Uri.parse(uri), "wt") ?: throw IOException("cannot open $uri")
        target.use { it.write(text.toByteArray(Charsets.UTF_8)) }
    }

    companion object {
        /** More than any gear file has: Fribbels' own for a thousand gears is a few megabytes. What the user picks
         *  through the system's picker can be anything, and all of it would be held in memory at once. */
        const val MOST_BYTES = 64 * 1024 * 1024

        /** v0.3.12: a file of [directory] replaced whole — as [AndroidGearFiles.write] does it, for a folder of the
         *  app's own that is not the one of the gear tab (the judgment's request, which the agent reads). Throws when
         *  it cannot be written. */
        internal fun writeWhole(directory: File, name: String, text: String) {
            val own = directory
            check(own.isDirectory || own.mkdirs() || own.isDirectory) { "cannot make ${own.path}" }
            val file = File(own, name)
            // what a write cut in the middle left behind
            own.listFiles { _, found -> found.startsWith("$name.") && found.endsWith(".tmp") }?.forEach { it.delete() }
            val fresh = File.createTempFile("$name.", ".tmp", own)
            try {
                fresh.writeText(text, Charsets.UTF_8)
                // the new file takes the old one's place in one step; the old one is never taken away first, so that a
                // rename that fails here leaves what was there
                if (!fresh.renameTo(file)) throw IOException("cannot put ${file.path} in place")
            } finally {
                fresh.delete()   // gone already when it was renamed; what is left of a write that failed goes
            }
        }

        /** The whole stream as text. [FileTooLargeException] once there is more of it than [most] bytes, read without
         *  holding more than that. */
        internal fun readWhole(stream: InputStream, most: Int = MOST_BYTES): String {
            val out = ByteArrayOutputStream()
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val read = stream.read(buffer)
                if (read < 0) break
                if (out.size() + read > most) throw FileTooLargeException(most)
                out.write(buffer, 0, read)
            }
            return out.toString(Charsets.UTF_8.name())
        }
    }
}
