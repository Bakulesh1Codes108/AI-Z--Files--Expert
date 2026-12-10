package com.aizfiles.expert

import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.documentfile.provider.DocumentFile
import org.json.JSONObject

/**
 * Offline Android UI for AI-Z Files Expert:
 * - Storage Access Framework folder picker (no broad storage permission needed)
 * - 8 switchable themes loaded from `assets/themes.json` (user customizable)
 * - Zero INTERNET permission in AndroidManifest.xml
 */
class MainActivity : AppCompatActivity() {
    private lateinit var rootLayout: LinearLayout
    private lateinit var statusText: TextView
    private lateinit var outputText: TextView
    private lateinit var themesJson: JSONObject

    private val folderPicker = registerForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri: Uri? ->
        if (uri != null) {
            contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            val tree = DocumentFile.fromTreeUri(this, uri) ?: return@registerForActivityResult
            val entries = LocalCurator.inspectFolder(tree)
            val lockedCount = entries.count { it.nsfwLocked }
            val secCount = entries.count { it.securityFlag != "none" }
            statusText.text = "Scanned ${entries.size} files | Locked NSFW: $lockedCount | Security: $secCount"
            outputText.text = entries.joinToString("\n") { e ->
                "[${e.topic}] ${e.name} (${e.category}, ${e.sizeBytes}B) sec=${e.securityFlag}"
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        themesJson = JSONObject(assets.open("themes.json").bufferedReader().use { it.readText() })

        rootLayout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(36, 48, 36, 36)
        }
        val title = TextView(this).apply {
            text = "AI-Z Files Expert (Offline Android)"
            textSize = 20f
        }
        val themeKeys = themesJson.getJSONObject("themes").keys().asSequence().toList()
        val themeSpinner = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, themeKeys)
        }
        val pickBtn = Button(this).apply {
            text = "Pick Folder to Scan"
            setOnClickListener { folderPicker.launch(null) }
        }
        statusText = TextView(this).apply { text = "Ready (100% offline — zero network permissions)" }
        outputText = TextView(this).apply { text = "Tap 'Pick Folder to Scan' to group files locally." }

        val applyThemeBtn = Button(this).apply {
            text = "Apply Theme"
            setOnClickListener {
                val chosen = themeSpinner.selectedItem as String
                val t = themesJson.getJSONObject("themes").getJSONObject(chosen)
                rootLayout.setBackgroundColor(Color.parseColor(t.getString("bg")))
                val fg = Color.parseColor(t.getString("text"))
                title.setTextColor(Color.parseColor(t.getString("accent")))
                statusText.setTextColor(fg)
                outputText.setTextColor(fg)
            }
        }

        rootLayout.addView(title)
        rootLayout.addView(themeSpinner)
        rootLayout.addView(applyThemeBtn)
        rootLayout.addView(pickBtn)
        rootLayout.addView(statusText)
        rootLayout.addView(outputText)
        setContentView(rootLayout)
    }
}
