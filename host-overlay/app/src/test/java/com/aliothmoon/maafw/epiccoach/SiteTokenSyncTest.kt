package com.aliothmoon.maafw.epiccoach

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * What the app makes of the tokens read from the site's storage. The site writes its token only when a login of its
 * own succeeds, so what the storage holds when a page has finished loading is what an earlier login left there.
 */
class SiteTokenSyncTest {

    private val clear = WebViewTokenBridge.clearScript()
    private fun write(token: String) = WebViewTokenBridge.writeScript(token)

    @Test
    fun `a token the site already held is taken only when the app has none of its own`() {
        // Logged out in the app: the site's own login becomes the app's
        SiteTokenSync("", clearSiteToken = false).apply {
            assertEquals(emptyList<String>(), onPageShown(loginReturn = false).scripts)
            assertEquals("site-old", pageShown("site-old", loginReturn = false))
        }

        // Logged in since by another way (mail, a pasted token): what the site still holds does not replace it,
        // valid or expired
        SiteTokenSync("app-new", clearSiteToken = false).apply {
            assertEquals(listOf(write("app-new")), onPageShown(loginReturn = false).scripts)
            assertNull(pageShown("site-old", loginReturn = false))
            assertNull("not when read again while the site is open", polled("site-old"))
            assertNull(polled(null))
        }
    }

    @Test
    fun `a login made on the site while it is open is taken, and the same token again is not news`() {
        SiteTokenSync("app-old", clearSiteToken = false).apply {
            onPageShown(loginReturn = false)
            pageShown("app-old", loginReturn = false)
            assertEquals("site-new", polled("site-new"))
            assertNull(polled("site-new"))
            assertNull("nor one that is merely written differently", polled(" site-new "))
        }
    }

    @Test
    fun `nothing read before a page of the site was shown counts`() {
        SiteTokenSync("app", clearSiteToken = false).apply {
            assertNull("no page shown yet", polled("whatever"))
            onPageShown(loginReturn = false)
            pageShown("app", loginReturn = false)
            assertNull(polled("app"))

            // The next page is loading: the storage still holds the old token until the site has it shown
            onPageStarted()
            assertNull(polled("other"))
            onPageShown(loginReturn = false)
            pageShown("app", loginReturn = false)
            assertNull(polled("app"))
        }
    }

    @Test
    fun `after a logout the site's token is removed first, then ours is written for a site that has none`() {
        SiteTokenSync("", clearSiteToken = true).apply {
            val page = onPageShown(loginReturn = false)
            assertEquals(listOf(clear), page.scripts)
            assertTrue(page.clearsSiteToken)
            assertNull(pageShown("", loginReturn = false))
            val later = onPageShown(loginReturn = false)
            assertFalse("asked of the first page only", later.clearsSiteToken)
            assertEquals(emptyList<String>(), later.scripts)
            assertEquals("a login made on the site after that", "site-new", polled("site-new"))
        }

        // Logged out, then logged in again before the site was opened: the old session still goes, ours follows it
        SiteTokenSync("app-new", clearSiteToken = true).apply {
            val page = onPageShown(loginReturn = false)
            assertEquals(listOf(clear, write("app-new")), page.scripts)
            assertTrue(page.clearsSiteToken)
            assertNull(pageShown("", loginReturn = false))
        }
    }

    @Test
    fun `nothing is written on a page where the site finishes a login of its own, and that login is taken`() {
        SiteTokenSync("app-old", clearSiteToken = false).apply {
            assertEquals(emptyList<String>(), onPageShown(loginReturn = true).scripts)
            assertEquals("site-new", pageShown("site-new", loginReturn = true))
        }
        // A logout still owed is the app's doing, not a change under the site's login: it is not held back
        SiteTokenSync("app-new", clearSiteToken = true).apply {
            assertEquals(listOf(clear), onPageShown(loginReturn = true).scripts)
        }
    }

    @Test
    fun `a token that goes away is not a logout`() {
        // Cleared on the site, or a moment when the storage cannot be read
        SiteTokenSync("", clearSiteToken = false).apply {
            onPageShown(loginReturn = false)
            pageShown("site-1", loginReturn = false)
            assertNull(polled(null))
            assertNull(polled(""))
        }
    }

    @Test
    fun `a page whose storage could not be read leaves later reads unworthy`() {
        SiteTokenSync("app-new", clearSiteToken = false).apply {
            onPageShown(loginReturn = false)
            assertNull(pageShown(null, loginReturn = false))
            assertNull("what turns up later is still nothing the user did", polled("site-old"))

            onPageShown(loginReturn = false)
            assertNull(pageShown("site-old", loginReturn = false))
            assertNull(polled("site-old"))
        }
    }

    @Test
    fun `a token adopted while the site is open is the app's from then on`() {
        SiteTokenSync("", clearSiteToken = false).apply {
            onPageShown(loginReturn = false)
            pageShown("site-1", loginReturn = false)
            appToken = "site-1"
            onPageStarted()
            assertEquals(listOf(write("site-1")), onPageShown(loginReturn = false).scripts)
        }
    }
}
