package com.aliothmoon.maafw.epiccoach

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive

/**
 * The two JavaScript snippets that keep this app's session token and epic7coach.com's own one in step, and the reading
 * of what `evaluateJavascript` hands back. No Android types, so the quoting is covered by plain JVM tests.
 */
object WebViewTokenBridge {

    /** The key the official site keeps its session token under, in the site's own localStorage. */
    const val STORAGE_KEY = "e7_google_session_token"

    private val json = Json { isLenient = true }

    /** Reads the site's token; an empty string when there is none or storage cannot be read. */
    fun readScript(): String =
        "(function(){try{return window.localStorage.getItem(${quote(STORAGE_KEY)})||'';}catch(e){return '';}})()"

    /** Writes our token into the site only when the site has none of its own. */
    fun writeScript(token: String): String = "(function(){try{" +
        "if(!window.localStorage.getItem(${quote(STORAGE_KEY)})){" +
        "window.localStorage.setItem(${quote(STORAGE_KEY)},${quote(token)});" +
        "}}catch(e){}})()"

    /** The token in the JSON string `evaluateJavascript` returned, or null for a missing, empty or non-string result. */
    fun decodeResult(raw: String?): String? {
        if (raw.isNullOrBlank()) return null
        val primitive = runCatching { json.parseToJsonElement(raw) }.getOrNull() as? JsonPrimitive ?: return null
        if (!primitive.isString) return null
        return primitive.content.trim().ifEmpty { null }
    }

    /** A value as a JSON string literal: quotes, backslashes and control characters cannot end the script. */
    private fun quote(value: String): String = JsonPrimitive(value).toString()
}
