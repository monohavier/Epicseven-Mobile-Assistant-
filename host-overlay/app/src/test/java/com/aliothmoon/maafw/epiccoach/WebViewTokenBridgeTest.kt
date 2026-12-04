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
    fun `decodeResult tells a storage that holds no token from one that could not be read`() {
        assertEquals("", WebViewTokenBridge.decodeResult("\"\""))
        assertNull("no answer", WebViewTokenBridge.decodeResult(null))
        assertNull(WebViewTokenBridge.decodeResult(""))
        assertNull("unreadable", WebViewTokenBridge.decodeResult("null"))
        assertNull(WebViewTokenBridge.decodeResult("undefined"))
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
    fun `readScript reads the site storage key, and answers null, not an empty token, when it cannot`() {
        val script = WebViewTokenBridge.readScript()
        assertTrue(script.contains(WebViewTokenBridge.STORAGE_KEY))
        assertTrue(script.contains("localStorage.getItem"))
        assertTrue(script.contains("catch(e){return null;}"))
    }

    @Test
    fun `clearScript removes the site storage key and swallows storage errors`() {
        val script = WebViewTokenBridge.clearScript()
        assertTrue(script.contains(WebViewTokenBridge.STORAGE_KEY))
        assertTrue(script.contains("localStorage.removeItem"))
        assertTrue(script.contains("catch"))
    }

    @Test
    fun `writeScript writes only a site that has no token of its own, and then has the site look at its storage`() {
        val script = WebViewTokenBridge.writeScript("t")
        val guard = script.indexOf("if(!window.localStorage.getItem(")
        val write = script.indexOf("setItem(")
        val tell = script.indexOf("dispatchEvent(new Event(")
        assertTrue("$script", guard in 0 until write && write < tell)
        // Inside the guard's braces, so that a site that kept its own token hears nothing
        val guardEnd = script.indexOf('}', guard + "if(!window.localStorage.getItem(".length)
        val keyEnd = script.indexOf(')', guard + "if(!window.localStorage.getItem(".length)
        val conditionEnd = script.indexOf('{', keyEnd)
        assertTrue("$script", write > conditionEnd && tell < script.indexOf('}', conditionEnd + 1))
        assertTrue(script.contains(WebViewTokenBridge.STORED_SESSION_EVENT))
    }

    @Test
    fun `clearScript has the site look at its storage once its token is gone, and says nothing when there was none`() {
        val script = WebViewTokenBridge.clearScript()
        val guard = script.indexOf("if(window.localStorage.getItem(")
        val remove = script.indexOf("removeItem(")
        val tell = script.indexOf("dispatchEvent(new Event(")
        assertTrue("$script", guard in 0 until remove && remove < tell)
        assertTrue(script.contains("!==null"))
        assertTrue(script.contains(WebViewTokenBridge.STORED_SESSION_EVENT))
    }
}
