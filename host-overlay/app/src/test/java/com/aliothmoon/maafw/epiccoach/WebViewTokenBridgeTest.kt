package com.aliothmoon.maafw.epiccoach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WebViewTokenBridgeTest {

    @Test
    fun `decodeResult unwraps the JSON string evaluateJavascript hands back`() {
        assertEquals("abc.def", WebViewTokenBridge.decodeResult("\"abc.def\""))
        assertEquals("a\"b", WebViewTokenBridge.decodeResult("\"a\\\"b\""))
        assertEquals("가나", WebViewTokenBridge.decodeResult("\"\\uac00\\ub098\""))
    }

    @Test
    fun `decodeResult treats null, empty and non-string results as no token`() {
        assertNull(WebViewTokenBridge.decodeResult(null))
        assertNull(WebViewTokenBridge.decodeResult(""))
        assertNull(WebViewTokenBridge.decodeResult("null"))
        assertNull(WebViewTokenBridge.decodeResult("undefined"))
        assertNull(WebViewTokenBridge.decodeResult("\"\""))
        assertNull(WebViewTokenBridge.decodeResult("42"))
        assertNull(WebViewTokenBridge.decodeResult("{\"a\":1}"))
    }

    @Test
    fun `writeScript embeds the token as a JSON string so quotes and backslashes cannot end the script`() {
        val script = WebViewTokenBridge.writeScript("to'k\"en\\x")
        assertTrue(script.contains(WebViewTokenBridge.STORAGE_KEY))
        // JSON string quoting: ' is left alone, " becomes \" and \ becomes \\
        assertTrue(script.contains("\"to'k\\\"en\\\\x\""))
    }

    @Test
    fun `readScript reads the site storage key and swallows storage errors`() {
        val script = WebViewTokenBridge.readScript()
        assertTrue(script.contains(WebViewTokenBridge.STORAGE_KEY))
        assertTrue(script.contains("localStorage.getItem"))
        assertTrue(script.contains("catch"))
    }
}
