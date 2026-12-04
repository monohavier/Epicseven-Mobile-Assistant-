package com.aliothmoon.maafw.epiccoach

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive

/**
 * The JavaScript snippets that keep this app's session token and epic7coach.com's own one in step, and the reading
 * of what `evaluateJavascript` hands back. No Android types, so the quoting is covered by plain JVM tests.
 */
object WebViewTokenBridge {

    /** The key the official site keeps its session token under, in the site's own localStorage. */
    const val STORAGE_KEY = "e7_google_session_token"

    /**
     * The event the site sends itself when it has stored or removed its token; it then looks at its storage again
     * and verifies what it finds. Its own name (read off the site's script on 2026-12-04), not a promise: should the
     * site drop it, what we write is still there, and the site sees it the next time it loads.
     */
    const val STORED_SESSION_EVENT = "epic7coach:stored-session-changed"

    private val json = Json { isLenient = true }

    /**
     * Reads the site's token: an empty string when the site's storage is readable and holds none, `null` when it
     * cannot be read at all (which is what a page that is not the site's own comes to).
     */
    fun readScript(): String =
        "(function(){try{return window.localStorage.getItem(${quote(STORAGE_KEY)})||'';}catch(e){return null;}})()"

    /**
     * Writes our token into the site when the site has none of its own, and has the site look at its storage right
     * away rather than at its next load.
     */
    fun writeScript(token: String): String = "(function(){try{" +
        "if(!window.localStorage.getItem(${quote(STORAGE_KEY)})){" +
        "window.localStorage.setItem(${quote(STORAGE_KEY)},${quote(token)});" +
        "window.dispatchEvent(new Event(${quote(STORED_SESSION_EVENT)}));" +
        "}}catch(e){}})()"

    /**
     * Removes the site's stored session token after an explicit logout so reopening the WebView does not log the app
     * back in, and has the site act logged-out right away.
     */
    fun clearScript(): String = "(function(){try{" +
        "if(window.localStorage.getItem(${quote(STORAGE_KEY)})!==null){" +
        "window.localStorage.removeItem(${quote(STORAGE_KEY)});" +
        "window.dispatchEvent(new Event(${quote(STORED_SESSION_EVENT)}));" +
        "}}catch(e){}})()"

    /**
     * The token in the JSON string `evaluateJavascript` returned: empty when the storage holds none, null when nothing
     * usable came back (no result, not a string, or a storage that could not be read).
     */
    fun decodeResult(raw: String?): String? {
        if (raw.isNullOrBlank()) return null
        val primitive = runCatching { json.parseToJsonElement(raw) }.getOrNull() as? JsonPrimitive ?: return null
        if (!primitive.isString) return null
        return primitive.content.trim()
    }

    /** A value as a JSON string literal: quotes, backslashes and control characters cannot end the script. */
    private fun quote(value: String): String = JsonPrimitive(value).toString()
}

/**
 * Decides which tokens read from the site's storage are news to the app, so that the app follows a login made on the
 * site, and nothing else.
 *
 * What the storage holds right after a page of the site has finished loading was there before this dialog touched
 * it: it is taken only when the app has no token of its own. A token left behind by an earlier login must not replace
 * one the user gave the app since (email login, a pasted token), and, when expired, must not pass for the app's own
 * session having ended. After that only a change counts, which is the user logging in on the site while it is open.
 * Nothing read before a page has finished loading counts, and a token that goes away is not a logout. A token is
 * null when the storage could not be read, and empty when it holds none.
 */
class SiteTokenSync(appToken: String, clearSiteToken: Boolean) {

    /** The app's token. The dialog keeps it current: one adopted while the site is open is the app's from then on. */
    var appToken: String = appToken

    /** Whether the app's logout still has to reach the site's storage. */
    private var clearPending = clearSiteToken

    /** Whether a page of the site has been shown and read, which is what later reads are compared with. */
    private var shown = false

    /** What the storage held right after that page was shown: empty when it held nothing. */
    private var tokenWhenShown: String? = null

    /** The token last handed over: the same one again is not news. */
    private var delivered: String? = null

    /** What to run on a page of the site that was just shown. */
    class ShownPage(val scripts: List<String>, val clearsSiteToken: Boolean)

    /** A page of the site started loading: what is read until it has been shown says nothing. */
    fun onPageStarted() {
        shown = false
    }

    /**
     * The scripts for a page of the site just shown, in order: the app's logout first, then the app's token for a
     * site that has none. A page whose address carries the result of a login is where the site finishes a login of its
     * own, and it drops that login if the stored token changes under it: nothing is written on such a page.
     */
    fun onPageShown(loginReturn: Boolean): ShownPage {
        val scripts = ArrayList<String>(2)
        var clears = false
        if (clearPending) {
            clearPending = false
            clears = true
            scripts += WebViewTokenBridge.clearScript()
        }
        if (appToken.isNotBlank() && !loginReturn) scripts += WebViewTokenBridge.writeScript(appToken)
        return ShownPage(scripts, clears)
    }

    /**
     * The storage as read right after that page was shown and the scripts ran. The token is handed over when the app
     * has none, or when the site finished a login of its own on that page; otherwise it was there before, and stays
     * the site's own affair.
     */
    fun pageShown(token: String?, loginReturn: Boolean): String? {
        if (token == null) {
            // Nothing could be read, so nothing is known about what the page held: later reads stay unworthy
            shown = false
            return null
        }
        shown = true
        tokenWhenShown = token
        return if (appToken.isBlank() || loginReturn) handOver(token) else null
    }

    /** The storage as read later while the site is open: handed over only when it is no longer what the page showed. */
    fun polled(token: String?): String? {
        if (!shown || token == tokenWhenShown) return null
        return handOver(token)
    }

    private fun handOver(token: String?): String? {
        val clean = token?.trim().orEmpty()
        if (clean.isEmpty() || clean == delivered) return null
        delivered = clean
        return clean
    }
}
