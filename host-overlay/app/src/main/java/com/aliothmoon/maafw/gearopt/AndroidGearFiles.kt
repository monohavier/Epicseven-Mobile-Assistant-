package com.aliothmoon.maafw.gearopt

import android.content.Context
import java.io.File
import java.io.IOException

/** [GearFiles] on the phone: the app's own files under `files/gearopt/`, written whole (a new file in place of the
 *  old one, so that a run cut in the middle leaves the old one), and the places the user picks through the system's
 *  file picker. */
class AndroidGearFiles(private val context: Context) : GearFiles {
    private val directory: File get() = File(context.filesDir, "gearopt")

    override fun read(name: String): String? {
        val file = File(directory, name)
        return if (file.isFile) file.readText(Charsets.UTF_8) else null
    }

    override fun write(name: String, text: String) {
        check(directory.isDirectory || directory.mkdirs()) { "cannot make ${directory.path}" }
        val file = File(directory, name)
        val fresh = File(directory, "$name.tmp")
        fresh.writeText(text, Charsets.UTF_8)
        if (!fresh.renameTo(file)) {
            file.delete()
            check(fresh.renameTo(file)) { "cannot replace ${file.path}" }
        }
    }

    override fun readPicked(uri: String): String =
        context.contentResolver.openInputStream(android.net.Uri.parse(uri))?.use { it.readBytes().toString(Charsets.UTF_8) }
            ?: throw IOException("cannot open $uri")

    override fun writePicked(uri: String, text: String) {
        val target = context.contentResolver.openOutputStream(android.net.Uri.parse(uri), "wt") ?: throw IOException("cannot open $uri")
        target.use { it.write(text.toByteArray(Charsets.UTF_8)) }
    }
}
