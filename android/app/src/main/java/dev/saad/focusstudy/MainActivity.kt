package dev.saad.focusstudy

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.res.ColorStateList
import android.database.ContentObserver
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.os.Build
import android.os.CancellationSignal
import android.os.Handler
import android.os.Looper
import android.util.AtomicFile
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.*
import android.text.Editable
import android.text.TextWatcher
import java.io.ByteArrayOutputStream
import java.io.File
import java.time.Instant
import java.time.format.DateTimeFormatter
import java.util.concurrent.Executors
import kotlin.math.roundToInt

class MainActivity : Activity() {
    private val backgroundColor = Color.rgb(17, 24, 39)
    private val panelColor = Color.rgb(30, 41, 59)
    private val ink = Color.rgb(241, 245, 249)
    private val muted = Color.rgb(168, 184, 207)
    private val purple = Color.rgb(176, 161, 255)
    private val executor = Executors.newSingleThreadExecutor()
    private val preferences by lazy { getSharedPreferences("study", MODE_PRIVATE) }
    private val cache by lazy { AtomicFile(File(filesDir, "snapshot.json")) }
    private lateinit var status: TextView
    private lateinit var content: LinearLayout
    private lateinit var period: Spinner
    private lateinit var search: EditText
    private lateinit var refresh: Button
    private var snapshot: StudyData? = null
    private var loading = false
    @Volatile private var readGeneration = 0
    private var activeRead: CancellationSignal? = null
    private val handler = Handler(Looper.getMainLooper())
    private val cacheLock = Any()
    private var observerUri: Uri? = null
    private val observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
        override fun onChange(selfChange: Boolean) { savedUri()?.let { load(it, false) } }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = backgroundColor
        window.navigationBarColor = backgroundColor
        val outer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(backgroundColor)
            setPadding(dp(18), dp(16), dp(18), dp(12))
        }
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
            outer.setOnApplyWindowInsetsListener { view, insets ->
                val bars = insets.getInsets(WindowInsets.Type.systemBars())
                val keyboard = insets.getInsets(WindowInsets.Type.ime())
                view.setPadding(dp(18) + bars.left, dp(16) + bars.top, dp(18) + bars.right, dp(12) + maxOf(bars.bottom, keyboard.bottom))
                insets
            }
        }
        val titleRow = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        titleRow.addView(text("Study dashboard", 25f, ink).apply { setTypeface(null, Typeface.BOLD) }, LinearLayout.LayoutParams(0, -2, 1f))
        titleRow.addView(Button(this).apply {
            text = "⋮"; contentDescription = "More options"
            setOnClickListener { anchor ->
                PopupMenu(this@MainActivity, anchor).apply {
                    menu.add("Choose another snapshot").setOnMenuItemClickListener { pick(); true }
                    menu.add("How sync works").setOnMenuItemClickListener { help(); true }
                    menu.add("Disconnect this file").setOnMenuItemClickListener { disconnect(); true }
                    show()
                }
            }
        }, LinearLayout.LayoutParams(dp(48), dp(48)))
        outer.addView(titleRow)
        status = text("Connect your private study snapshot from Google Drive.", 12f, muted)
        status.setPadding(0, dp(8), 0, dp(8)); outer.addView(status)
        val actions = LinearLayout(this)
        actions.addView(button("Connect Google Drive") { pick() }, LinearLayout.LayoutParams(0, dp(48), 1f))
        refresh = button("Refresh") { savedUri()?.let { load(it, true) } ?: pick() }
        actions.addView(refresh, LinearLayout.LayoutParams(dp(100), dp(48)))
        outer.addView(actions)
        period = Spinner(this)
        period.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item,
            listOf("Today at last sync", "Last 7 days", "Last 30 days", "All time"))
        period.setSelection(preferences.getInt("period", 1).coerceIn(0, 3))
        period.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                preferences.edit().putInt("period", position).apply(); render()
            }
        }
        outer.addView(period, LinearLayout.LayoutParams(-1, dp(48)))
        search = EditText(this).apply {
            hint = "Search topics"; setTextColor(ink); setHintTextColor(muted); setSingleLine(true)
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) { render() }
                override fun afterTextChanged(s: Editable?) = Unit
            })
        }
        outer.addView(search, LinearLayout.LayoutParams(-1, dp(48)))
        content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val scroll = ScrollView(this).apply { isFillViewport = true; addView(content) }
        outer.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        setContentView(outer)
        try {
            cache.openRead().use { snapshot = StudyData.parse(it.readBytes().toString(Charsets.UTF_8)) }
        } catch (_: Exception) { }
        render()
    }

    override fun onStart() {
        super.onStart()
        savedUri()?.let { uri ->
            try { contentResolver.registerContentObserver(uri, false, observer); observerUri = uri } catch (_: Exception) { }
            load(uri, false)
        }
    }

    override fun onStop() {
        if (observerUri != null) { contentResolver.unregisterContentObserver(observer); observerUri = null }
        super.onStop()
    }

    override fun onDestroy() { readGeneration++; activeRead?.cancel(); executor.shutdownNow(); super.onDestroy() }

    private fun savedUri(): Uri? = preferences.getString("uri", null)?.let { Uri.parse(it) }

    private fun pick() {
        if (loading) { readGeneration++; activeRead?.cancel(); loading = false; refresh.isEnabled = true }
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("application/json", "text/plain", "application/octet-stream"))
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
        }
        startActivityForResult(intent, 100)
    }

    @Deprecated("Uses the platform document picker without additional libraries")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != 100 || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        try {
            contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        } catch (_: SecurityException) {
            AlertDialog.Builder(this).setTitle("File access").setMessage("This provider did not allow a lasting connection. You can reopen the snapshot if access expires.").setPositiveButton("OK", null).show()
        }
        load(uri, true, true)
    }

    private fun load(uri: Uri, manual: Boolean, reconnect: Boolean = false) {
        if (loading || isDestroyed) return
        loading = true; refresh.isEnabled = false
        val generation = ++readGeneration
        val signal = CancellationSignal(); activeRead = signal
        val timeout = Runnable { signal.cancel() }; handler.postDelayed(timeout, 30000)
        status.text = "Reading your private snapshot…"
        executor.execute {
            try {
                if (manual) try { contentResolver.refresh(uri, null, signal) } catch (_: Exception) { }
                val bytes = contentResolver.openAssetFileDescriptor(uri, "r", signal)?.use { descriptor -> descriptor.createInputStream().use { input ->
                    val output = ByteArrayOutputStream()
                    val block = ByteArray(32 * 1024)
                    while (true) {
                        val count = input.read(block)
                        if (count < 0) break
                        require(output.size() + count <= 8 * 1024 * 1024) { "The snapshot is too large." }
                        output.write(block, 0, count)
                    }
                    output.toByteArray()
                } } ?: throw IllegalArgumentException("The selected file could not be read.")
                val parsed = StudyData.parse(bytes.toString(Charsets.UTF_8))
                val existing = try { cache.openRead().use { StudyData.parse(it.readBytes().toString(Charsets.UTF_8)) } } catch (_: Exception) { null }
                if (!reconnect && existing != null && parsed.generated < existing.generated) {
                    throw IllegalArgumentException("Google Drive returned an older copy. Your newer saved data is retained; try Refresh again after Drive finishes syncing.")
                }
                synchronized(cacheLock) {
                    if (generation != readGeneration) return@execute
                    val output = cache.startWrite()
                    try { output.write(bytes); cache.finishWrite(output) } catch (failure: Exception) { cache.failWrite(output); throw failure }
                    if (reconnect) preferences.edit().putString("uri", uri.toString()).apply()
                }
                runOnUiThread {
                    if (!isDestroyed && generation == readGeneration) {
                        snapshot = parsed; loading = false; refresh.isEnabled = true; render()
                    }
                }
            } catch (failure: Exception) {
                val detail = if (failure is IllegalArgumentException) failure.message ?: "Invalid snapshot." else
                    "The file is unavailable. Check Google Drive and your connection, or choose Focus Study Snapshot.json again."
                runOnUiThread {
                    if (!isDestroyed && generation == readGeneration) {
                        loading = false; refresh.isEnabled = true; render()
                        status.text = "Refresh unavailable · showing saved data"
                        if (manual) AlertDialog.Builder(this).setTitle("Could not refresh").setMessage(detail).setPositiveButton("OK", null).show()
                    }
                }
            } finally { handler.removeCallbacks(timeout) }
        }
    }

    private fun render() {
        if (!::content.isInitialized) return
        content.removeAllViews()
        val data = snapshot
        if (data == null) {
            val card = card()
            card.addView(text("Your study progress, in an app", 20f, ink))
            card.addView(text("1. Keep the Focus Timer running on your PC.\n2. Tap Connect Google Drive.\n3. In the system picker, open Google Drive and choose Focus Study Snapshot.json.\n\nAfter the first connection, this dashboard also works offline. No account token is stored in this app.", 15f, muted).apply { setPadding(0, dp(14), 0, 0) })
            content.addView(card); return
        }
        val formatter = DateTimeFormatter.ofPattern("MMM d, yyyy · h:mm a").withZone(data.zone)
        status.text = "PC snapshot: ${formatter.format(Instant.ofEpochMilli(data.generated))}\n${data.zone.id} · cached for offline viewing"
        val key = StudyData.periods[period.selectedItemPosition.coerceIn(0, 3)]
        val stats = LinearLayout(this)
        stats.addView(metric("Focus time", duration(data.totals.getValue(key))), LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(8) })
        stats.addView(metric("Pomodoros", data.completed.getValue(key).toString()), LinearLayout.LayoutParams(0, -2, 1f))
        content.addView(stats)
        content.addView(text("Daily focus", 18f, ink).apply { setPadding(0, dp(18), 0, dp(4)) })
        val count = when (key) { "1" -> 1; "30" -> 30; else -> 7 }
        val days = (count - 1 downTo 0).map { data.today.minusDays(it.toLong()) }
        content.addView(DailyChart(days.map { it.toString().substring(5) to (data.daily[it] ?: 0.0) }), LinearLayout.LayoutParams(-1, dp(160)))
        content.addView(text("Topics", 18f, ink).apply { setPadding(0, dp(18), 0, dp(4)) })
        val query = search.text.toString().trim()
        val topics = data.topics.filter { it.name.contains(query, true) || it.notes.contains(query, true) }
            .sortedWith(compareBy<Topic> { it.status == "archived" }.thenByDescending { it.seconds.getValue(key) })
        if (topics.isEmpty()) content.addView(text("No matching topics.", 14f, muted))
        for (topic in topics) {
            val item = card()
            item.addView(text(topic.name, 18f, ink).apply { setTypeface(null, Typeface.BOLD) })
            item.addView(text(topic.status.replaceFirstChar { it.uppercase() } + " · " + duration(topic.seconds.getValue(key)) + " in this period", 13f, muted))
            item.addView(text("All time: " + duration(topic.seconds.getValue("all")), 13f, ink))
            if (topic.goalMinutes > 0) {
                val progress = (topic.seconds.getValue("all") / (topic.goalMinutes * 60)).coerceIn(0.0, 1.0)
                item.addView(ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
                    max = 1000; setProgress((progress * 1000).roundToInt()); progressTintList = ColorStateList.valueOf(purple)
                    contentDescription = "Time goal ${(progress * 100).roundToInt()} percent"
                }, LinearLayout.LayoutParams(-1, dp(12)))
                item.addView(text("${(progress * 100).roundToInt()}% of a ${duration(topic.goalMinutes * 60)} time goal", 12f, muted))
            }
            if (topic.notes.isNotBlank()) item.addView(text(topic.notes, 13f, muted).apply { setPadding(0, dp(8), 0, 0) })
            content.addView(item, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        }
        content.addView(text("Recent activity", 18f, ink).apply { setPadding(0, dp(18), 0, dp(8)) })
        val names = data.topics.associate { it.id to it.name }
        for (row in data.recent.take(20)) {
            val date = DateTimeFormatter.ofPattern("MMM d · h:mm a").withZone(data.zone).format(Instant.ofEpochMilli(row.started))
            content.addView(text("${names[row.topicId] ?: "Unassigned"} · ${duration(row.seconds)}\n$date · ${if (row.legacy) "Historical session" else row.reason}", 13f, muted).apply { setPadding(0, 0, 0, dp(12)) })
        }
        content.addView(text("Private viewing companion. Edit topics on your PC. The PC syncs every five minutes while the timer runs; Drive may cache updates. Time goals measure effort, not mastery.", 12f, muted).apply { setPadding(0, dp(12), 0, dp(18)) })
    }

    private fun help() {
        AlertDialog.Builder(this).setTitle("Private sync").setMessage("Your PC updates Focus Study Snapshot.json in your own Google Drive. Connect to that file through Android’s system picker.\n\nThis app reads the selected file and keeps a private offline copy. Google Drive handles account sign-in and downloads. Refresh asks the provider for an updated copy, but availability depends on Drive. The snapshot date is always shown.\n\nEdit topics on your PC. No PC credentials, analytics, ads or public sharing are included.").setPositiveButton("OK", null).show()
    }

    private fun disconnect() {
        AlertDialog.Builder(this).setTitle("Disconnect this file?").setMessage("Your Google Drive file and PC history remain intact. This removes only this app’s connection and saved copy.")
            .setNegativeButton("Cancel", null).setPositiveButton("Disconnect") { _, _ ->
                readGeneration++; activeRead?.cancel(); loading = false; refresh.isEnabled = true
                savedUri()?.let { try { contentResolver.releasePersistableUriPermission(it, Intent.FLAG_GRANT_READ_URI_PERMISSION) } catch (_: Exception) { } }
                synchronized(cacheLock) { preferences.edit().remove("uri").apply(); cache.delete() }
                snapshot = null; render()
                status.text = "Connect your private study snapshot from Google Drive."
            }.show()
    }

    private fun dp(value: Int) = (value * resources.displayMetrics.density).roundToInt()
    private fun text(value: String, size: Float, color: Int) = TextView(this).apply { text = value; textSize = size; setTextColor(color) }
    private fun button(value: String, action: () -> Unit) = Button(this).apply { text = value; isAllCaps = false; setOnClickListener { action() } }
    private fun card() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL; setPadding(dp(14), dp(14), dp(14), dp(14))
        background = GradientDrawable().apply { setColor(panelColor); cornerRadius = dp(12).toFloat() }
    }
    private fun metric(title: String, value: String) = card().apply {
        addView(text(title, 12f, muted)); addView(text(value, 24f, ink).apply { setTypeface(null, Typeface.BOLD) })
    }

    private inner class DailyChart(private val values: List<Pair<String, Double>>) : View(this@MainActivity) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        init { contentDescription = values.joinToString { "${it.first}: ${duration(it.second)}" } }
        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            canvas.drawColor(panelColor)
            val maximum = maxOf(60.0, values.maxOfOrNull { it.second } ?: 60.0)
            val slot = (width - dp(20)).toFloat() / values.size.coerceAtLeast(1)
            val base = height - dp(28).toFloat()
            values.forEachIndexed { index, item ->
                val left = dp(10) + index * slot
                val bar = ((height - dp(45)) * item.second / maximum).toFloat()
                paint.color = purple; canvas.drawRect(left, base - bar, left + maxOf(dp(2).toFloat(), slot - dp(4)), base, paint)
                if (index % maxOf(1, (values.size + 5) / 6) == 0) {
                    paint.color = muted; paint.textSize = dp(10).toFloat(); canvas.drawText(item.first, left, height - dp(9).toFloat(), paint)
                }
            }
        }
    }
}
