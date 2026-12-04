package com.aliothmoon.maafw.epiccoach

import android.annotation.SuppressLint
import android.content.Intent
import android.net.Uri
import android.os.Message
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.OpenInBrowser
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive

private const val EPICCOACH_WEB_URL = "https://epic7coach.com/"
private const val EPICCOACH_HOST = "epic7coach.com"

/** How often the site's storage is read for its session token while the dialog is open. */
private const val TOKEN_POLL_MS = 500L

private fun isOfficialSite(url: String): Boolean {
    val uri = Uri.parse(url)
    return uri.scheme.equals("https", ignoreCase = true) && uri.host.equals(EPICCOACH_HOST, ignoreCase = true)
}

/** Google answers an embedded browser with a page whose address says so; that is the one case worth a notice. */
private fun googleRefusesEmbedded(url: String): Boolean = "disallowed_useragent" in url

private fun isGoogleAccountPage(url: String): Boolean {
    val host = Uri.parse(url).host?.lowercase() ?: return false
    return host == "accounts.google.com" || host.endsWith(".accounts.google.com")
}

/**
 * Whether the address of a page of the site carries what a login elsewhere sent it back: the site finishes that login
 * on this page, by its own account of its storage.
 */
private fun carriesLogin(url: String): Boolean {
    val query = Uri.parse(url)
    return query.getQueryParameter("auth_code") != null || query.getQueryParameter("session_token") != null
}

/**
 * In-app WebView opening the official Epic7Coach web app so the user can log in there and set up the hero roster,
 * preban presets and Patreon tier. The site keeps its session token in its own localStorage under
 * [WebViewTokenBridge.STORAGE_KEY]; this dialog hands that token to [onTokenSynced] and, the other way round, gives
 * the site ours when it has none. Which reads of the site's storage are worth handing over is [SiteTokenSync]'s to
 * say: a login made on the site while it is open, and no token that was there before.
 *
 * The token is read while the dialog is open, not on the way out: the site writes it without a page load, and the
 * WebView is destroyed the moment the dialog closes, which would swallow a read asked for at that point.
 *
 * When the app was logged out of, [clearExistingSiteToken] has the site's stored token removed before anything is
 * read, and [onSiteTokenCleared] says so once it is.
 *
 * Google OAuth inside embedded WebViews can be blocked by Google's `disallowed_useragent` policy. This dialog does not
 * disguise itself; it notices the refusal and points to email login or to a browser plus the token field.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
internal fun EpicCoachWebViewDialog(
    savedSessionToken: String,
    clearExistingSiteToken: Boolean = false,
    onSiteTokenCleared: () -> Unit = {},
    onTokenSynced: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    val currentOnTokenSynced by rememberUpdatedState(onTokenSynced)
    val currentOnSiteTokenCleared by rememberUpdatedState(onSiteTokenCleared)
    val currentSavedToken by rememberUpdatedState(savedSessionToken)

    /** Which tokens read from the site's storage are news; it outlives a token adopted while the site is open. */
    val siteSync = remember { SiteTokenSync(savedSessionToken, clearExistingSiteToken) }
    var mainWebView by remember { mutableStateOf<WebView?>(null) }
    var popupWebView by remember { mutableStateOf<WebView?>(null) }
    var googleBlockedNotice by remember { mutableStateOf(false) }

    /** Reads the site's token from the storage of the page [webView] shows, and gives it to [take]. */
    fun readTokenFrom(webView: WebView?, take: (String?) -> Unit) {
        // Not the site's page, then not the site's storage: a third party's is none of our business either
        val url = webView?.url ?: return
        if (!isOfficialSite(url)) return
        webView.evaluateJavascript(WebViewTokenBridge.readScript()) { raw -> take(WebViewTokenBridge.decodeResult(raw)) }
    }

    /** A token read while the site is open: news only when the user logged in on the site. */
    fun takePolled(token: String?) {
        siteSync.appToken = currentSavedToken
        siteSync.polled(token)?.let { currentOnTokenSynced(it) }
    }

    /** A page of the site has been shown: what the app owes the site's storage is written, then the storage is read. */
    fun pageShown(view: WebView, url: String) {
        if (!isOfficialSite(url)) return
        siteSync.appToken = currentSavedToken
        val loginReturn = carriesLogin(url)
        val page = siteSync.onPageShown(loginReturn)
        fun read() = readTokenFrom(view) { token ->
            siteSync.pageShown(token, loginReturn)?.let { currentOnTokenSynced(it) }
        }
        // One script after the other, each once the one before has run, and the read last of all
        fun runScripts(remaining: List<String>, clears: Boolean) {
            if (remaining.isEmpty()) {
                read()
            } else {
                view.evaluateJavascript(remaining.first()) {
                    // Told only once the site's token is really gone: until then the logout is still owed
                    if (clears) currentOnSiteTokenCleared()
                    runScripts(remaining.drop(1), clears = false)
                }
            }
        }
        runScripts(page.scripts, clears = page.clearsSiteToken)
    }

    LaunchedEffect(mainWebView) {
        // The site writes its token after its own login call answers, with no page load to wait for
        while (isActive) {
            readTokenFrom(mainWebView) { takePolled(it) }
            delay(TOKEN_POLL_MS)
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            // Destroy any popup that was created just before dismiss and never reached AndroidView.onRelease
            popupWebView?.let { it.stopLoading(); it.destroy() }
            popupWebView = null
            mainWebView = null
        }
    }

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Surface(
            modifier = Modifier.fillMaxSize(),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column(modifier = Modifier.fillMaxSize()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "에픽코치 공식 페이지",
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Text(
                            text = "로그인 · 로스터 · 프리밴 · Patreon 세팅 후 완료를 누르세요",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    IconButton(onClick = {
                        runCatching {
                            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(EPICCOACH_WEB_URL)))
                        }
                    }) {
                        Icon(Icons.Outlined.OpenInBrowser, contentDescription = "브라우저에서 열기")
                    }
                    TextButton(onClick = onDismiss) {
                        Text("완료")
                    }
                    IconButton(onClick = onDismiss) {
                        Icon(Icons.Outlined.Close, contentDescription = "닫기")
                    }
                }

                if (googleBlockedNotice) {
                    Surface(
                        color = MaterialTheme.colorScheme.errorContainer,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = 4.dp),
                        shape = MaterialTheme.shapes.small,
                    ) {
                        Text(
                            text = "Google 보안 정책으로 내장 창에서 Google 로그인이 차단되었습니다. " +
                                "옵션 화면의 이메일 로그인을 쓰거나, 오른쪽 위 브라우저 버튼으로 Chrome에서 로그인한 뒤 " +
                                "옵션의 「토큰 직접 연동」에 세션 토큰을 붙여 넣어 주세요.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onErrorContainer,
                            modifier = Modifier.padding(10.dp),
                        )
                    }
                }

                Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                    AndroidView(
                        modifier = Modifier.fillMaxSize(),
                        factory = { ctx ->
                            WebView(ctx).apply {
                                layoutParams = ViewGroup.LayoutParams(
                                    ViewGroup.LayoutParams.MATCH_PARENT,
                                    ViewGroup.LayoutParams.MATCH_PARENT,
                                )
                                CookieManager.getInstance().setAcceptCookie(true)
                                CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)
                                settings.apply {
                                    javaScriptEnabled = true
                                    domStorageEnabled = true
                                    setSupportMultipleWindows(true)
                                    javaScriptCanOpenWindowsAutomatically = true
                                    mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                                    // The pages shown come from the site; nothing of the phone's is reachable from them
                                    allowFileAccess = false
                                    allowContentAccess = false
                                    setGeolocationEnabled(false)
                                }
                                webViewClient = officialSiteClient(
                                    onPageStarted = { siteSync.onPageStarted() },
                                    onPageShown = { view, url -> pageShown(view, url) },
                                    onGoogleRefused = { googleBlockedNotice = true },
                                )
                                webChromeClient = object : WebChromeClient() {
                                    override fun onCreateWindow(
                                        view: WebView?,
                                        isDialog: Boolean,
                                        isUserGesture: Boolean,
                                        resultMsg: Message?,
                                    ): Boolean {
                                        val transport = resultMsg?.obj as? WebView.WebViewTransport ?: return false
                                        val child = WebView(ctx).apply {
                                            layoutParams = ViewGroup.LayoutParams(
                                                ViewGroup.LayoutParams.MATCH_PARENT,
                                                ViewGroup.LayoutParams.MATCH_PARENT,
                                            )
                                            CookieManager.getInstance().setAcceptCookie(true)
                                            CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)
                                            settings.apply {
                                                javaScriptEnabled = true
                                                domStorageEnabled = true
                                                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                                                allowFileAccess = false
                                                allowContentAccess = false
                                                setGeolocationEnabled(false)
                                            }
                                            webViewClient = officialSiteClient(
                                                // A page of the login popup says nothing new; the site's own page is still the one shown
                                                onPageStarted = {},
                                                onPageShown = { _, _ -> readTokenFrom(mainWebView) { takePolled(it) } },
                                                onGoogleRefused = { googleBlockedNotice = true },
                                            )
                                            webChromeClient = object : WebChromeClient() {
                                                override fun onCloseWindow(window: WebView?) {
                                                    // The site has taken the login in by now; read the token at once
                                                    readTokenFrom(mainWebView) { takePolled(it) }
                                                    popupWebView = null
                                                }
                                            }
                                        }
                                        popupWebView?.let { previous ->
                                            previous.stopLoading()
                                            previous.destroy()
                                        }
                                        popupWebView = child
                                        transport.webView = child
                                        resultMsg.sendToTarget()
                                        return true
                                    }
                                }
                                loadUrl(EPICCOACH_WEB_URL)
                                mainWebView = this
                            }
                        },
                        // Compose detaches the view first; destroying an attached WebView is what must be avoided
                        onRelease = {
                            if (mainWebView === it) mainWebView = null
                            it.stopLoading()
                            it.destroy()
                        },
                    )

                    popupWebView?.let { child ->
                        Surface(
                            modifier = Modifier.fillMaxSize(),
                            color = MaterialTheme.colorScheme.background,
                        ) {
                            Column(modifier = Modifier.fillMaxSize()) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(horizontal = 12.dp, vertical = 4.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                ) {
                                    Text("로그인 창", style = MaterialTheme.typography.titleSmall)
                                    IconButton(onClick = {
                                        readTokenFrom(mainWebView) { takePolled(it) }
                                        popupWebView = null
                                    }) {
                                        Icon(Icons.Outlined.Close, contentDescription = "팝업 닫기")
                                    }
                                }
                                key(child) {
                                    AndroidView(
                                        modifier = Modifier.weight(1f).fillMaxWidth(),
                                        factory = { child },
                                        onRelease = {
                                            if (popupWebView === it) popupWebView = null
                                            it.stopLoading()
                                            it.destroy()
                                        },
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

private fun officialSiteClient(
    onPageStarted: () -> Unit,
    onPageShown: (WebView, String) -> Unit,
    onGoogleRefused: () -> Unit,
): WebViewClient = object : WebViewClient() {
    override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
        super.onPageStarted(view, url, favicon)
        onPageStarted()
    }

    override fun onPageFinished(view: WebView, url: String?) {
        super.onPageFinished(view, url)
        if (url != null) {
            if (googleRefusesEmbedded(url)) onGoogleRefused()
            onPageShown(view, url)
        }
    }

    override fun onReceivedError(
        view: WebView?,
        request: WebResourceRequest?,
        error: WebResourceError?,
    ) {
        super.onReceivedError(view, request, error)
        // Only the page itself failing counts; a blocked tracker or font from the same host says nothing
        val url = request?.url?.toString()
        if (request?.isForMainFrame == true && url != null && isGoogleAccountPage(url)) onGoogleRefused()
    }
}
