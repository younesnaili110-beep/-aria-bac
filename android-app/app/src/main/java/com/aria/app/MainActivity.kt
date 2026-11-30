package com.aria.app

import android.app.Activity
import android.app.AlertDialog
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

class MainActivity : Activity() {
    private lateinit var webView: WebView
    private val preferences by lazy { getSharedPreferences("aria_settings", MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.rgb(18, 18, 18)
        window.navigationBarColor = Color.rgb(18, 18, 18)

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.rgb(18, 18, 18))
        }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = android.view.Gravity.CENTER_VERTICAL
            setPadding(12, 4, 8, 4)
            setBackgroundColor(Color.rgb(30, 30, 30))
        }
        val title = TextView(this).apply {
            text = "🤖 ARIA"
            textSize = 18f
            setTextColor(Color.WHITE)
        }
        header.addView(title, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        header.addView(Button(this).apply {
            text = "تغيير الرابط"
            setOnClickListener { askForServerUrl() }
        })
        root.addView(header, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        ))

        webView = WebView(this).apply {
            setBackgroundColor(Color.rgb(18, 18, 18))
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.setSupportZoom(false)
            webChromeClient = WebChromeClient()
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(
                    view: WebView?,
                    request: WebResourceRequest,
                ): Boolean = request.url.scheme != "https"
            }
        }
        root.addView(webView, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            0,
            1f,
        ))
        setContentView(root)

        val savedUrl = preferences.getString("server_url", null)
        if (savedUrl.isNullOrBlank()) askForServerUrl() else webView.loadUrl(savedUrl)
    }

    private fun askForServerUrl() {
        val input = EditText(this).apply {
            hint = "https://aria-app.onrender.com"
            setSingleLine(true)
            setText(preferences.getString("server_url", ""))
            setSelection(text.length)
        }
        AlertDialog.Builder(this)
            .setTitle("رابط تطبيق ARIA")
            .setMessage("أدخل رابط Render المنشور الذي يبدأ بـ https://")
            .setView(input)
            .setCancelable(false)
            .setPositiveButton("فتح التطبيق", null)
            .show()
            .also { dialog ->
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                    var entered = input.text.toString().trim()
                    if (entered.isNotEmpty() && !entered.contains("://")) {
                        entered = "https://$entered"
                    }
                    val uri = runCatching { Uri.parse(entered) }.getOrNull()
                    if (uri == null || uri.scheme != "https" || uri.host.isNullOrBlank()) {
                        input.error = "أدخل رابطاً صحيحاً يبدأ بـ https://"
                        return@setOnClickListener
                    }
                    preferences.edit().putString("server_url", uri.toString().trimEnd('/')).apply()
                    webView.loadUrl(uri.toString().trimEnd('/'))
                    dialog.dismiss()
                }
            }
    }

    @Deprecated("Use the system back gesture on newer Android versions")
    override fun onBackPressed() {
        if (::webView.isInitialized && webView.canGoBack()) {
            webView.goBack()
        } else {
            super.onBackPressed()
        }
    }
}

