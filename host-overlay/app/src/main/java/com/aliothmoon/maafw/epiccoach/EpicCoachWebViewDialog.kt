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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties

private const val EPICCOACH_WEB_URL = "https://epic7coach.com/"
private const val SESSION_STORAGE_KEY = "e7_google_session_token"

/**
 * In-app WebView opening the official Epic7Coach web app so the user can configure Patreon tier,
 * hero roster, preban presets, and web login. Syncs `localStorage["e7_google_session_token"]`
 * bidirectionally with the native controller.
 *
 * Google OAuth inside embedded WebViews can be blocked by Google's `disallowed_useragent` policy;
 * instead of spoofing User-Agent, this dialog detects the error and directs the user to either
 * Email login or external browser + session token sync.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
internal fun EpicCoachWebViewDialog(
    savedSessionToken: String,
    onTokenSynced: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    var mainWebView by remember { mutableStateOf<WebView?>(null) }
    var popupWebView by remember { mutableStateOf<WebView?>(null) }
    var googleBlockedNotice by remember { mutableStateOf(false) }

    fun pullTokenFrom(webView: WebView?) {
        webView?.evaluateJavascript(
            "(function(){try{return window.localStorage.getItem('$SESSION_STORAGE_KEY')||'';}catch(e){return '';}})()",
        ) { raw ->
            val unquoted = raw?.trim()?.removeSurrounding("\"")?.replace("\\\"", "\"")?.trim().orEmpty()
            if (unquoted.isNotEmpty() && unquoted != "null" && unquoted != "undefined") {
                onTokenSynced(unquoted)
            }
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            popupWebView?.destroy()
            mainWebView?.destroy()
        }
    }

    Dialog(
        onDismissRequest = {
            pullTokenFrom(mainWebView)
            onDismiss()
        },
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
                    TextButton(onClick = {
                        pullTokenFrom(mainWebView)
                        onDismiss()
                    }) {
                        Text("완료")
                    }
                    IconButton(onClick = {
                        pullTokenFrom(mainWebView)
                        onDismiss()
                    }) {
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
                                "옵션 화면의 이메일 로그인을 쓰거나, 오른쪽 위 브라우저 버튼으로 Chrome에서 로그인한 뒤 세션 토큰을 연동해 주세요.",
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
                                }
                                webViewClient = object : WebViewClient() {
                                    override fun onPageFinished(view: WebView?, url: String?) {
                                        super.onPageFinished(view, url)
                                        if (url != null && url.startsWith("https://epic7coach.com")) {
                                            if (savedSessionToken.isNotBlank()) {
                                                val escaped = savedSessionToken.replace("\\", "\\\\").replace("'", "\\'")
                                                view?.evaluateJavascript(
                                                    "(function(){try{if(!window.localStorage.getItem('$SESSION_STORAGE_KEY')){window.localStorage.setItem('$SESSION_STORAGE_KEY','$escaped');}}catch(e){}})()",
                                                    null,
                                                )
                                            }
                                            pullTokenFrom(view)
                                        }
                                    }

                                    override fun onReceivedError(
                                        view: WebView?,
                                        request: WebResourceRequest?,
                                        error: WebResourceError?,
                                    ) {
                                        super.onReceivedError(view, request, error)
                                        val url = request?.url?.toString().orEmpty()
                                        if ("accounts.google.com" in url) {
                                            googleBlockedNotice = true
                                        }
                                    }
                                }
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
                                            settings.javaScriptEnabled = true
                                            settings.domStorageEnabled = true
                                            webViewClient = object : WebViewClient() {
                                                override fun onPageFinished(childView: WebView?, url: String?) {
                                                    super.onPageFinished(childView, url)
                                                    if (url != null && "disallowed_useragent" in url) {
                                                        googleBlockedNotice = true
                                                    }
                                                }
                                            }
                                            webChromeClient = object : WebChromeClient() {
                                                override fun onCloseWindow(window: WebView?) {
                                                    popupWebView?.destroy()
                                                    popupWebView = null
                                                    pullTokenFrom(mainWebView)
                                                }
                                            }
                                        }
                                        popupWebView?.destroy()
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
                                        child.destroy()
                                        popupWebView = null
                                        pullTokenFrom(mainWebView)
                                    }) {
                                        Icon(Icons.Outlined.Close, contentDescription = "팝업 닫기")
                                    }
                                }
                                AndroidView(
                                    modifier = Modifier.weight(1f).fillMaxWidth(),
                                    factory = { child },
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}
