package ch.gambitgear.otb

import android.app.ActivityManager
import android.app.ApplicationExitInfo
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.Process
import android.os.SystemClock
import android.graphics.Rect
import com.chaquo.python.Python
import com.google.android.gms.auth.api.identity.AuthorizationRequest
import com.google.android.gms.auth.api.identity.ClearTokenRequest
import com.google.android.gms.auth.api.identity.Identity
import com.google.android.gms.common.ConnectionResult
import com.google.android.gms.common.GoogleApiAvailability
import com.google.android.gms.common.api.ApiException
import com.google.android.gms.common.api.Scope
import com.chaquo.python.android.AndroidPlatform
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import androidx.core.content.FileProvider
import io.flutter.plugin.common.MethodChannel
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * Bridge between the Flutter UI and the Python book logic.
 * Every call on the "otb/core" channel runs the function of the same name in
 * otb_bridge.py, with the call's argument list; the function returns JSON text.
 */
class MainActivity : FlutterActivity() {
    // One worker thread: the Python book is not shared between threads.
    private val worker = Executors.newSingleThreadExecutor()
    // Syncing waits for Google, so it has a thread of its own: the board goes
    // on meanwhile. It works on the book files only (locked in otb_core).
    private val syncWorker = Executors.newSingleThreadExecutor()
    // Problem reports have one too: they must work while the book's hangs.
    private val reportWorker = Executors.newSingleThreadExecutor()
    private val ui = Handler(Looper.getMainLooper())
    // The Flutter call waiting for the answer of Google's sign-in sheet.
    private var authorizing: MethodChannel.Result? = null

    override fun onPostResume() {
        super.onPostResume()
        // Android outlines the focused view after a hardware key (e.g. a
        // Bluetooth keyboard typing a note) and keeps the outline around the
        // whole app; Flutter shows focus itself.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            findViewById<android.view.View>(FLUTTER_VIEW_ID)?.defaultFocusHighlightEnabled = false
        }
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        logCrashes()
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(this))
        }
        // Areas where Android's back gesture is off (the lower edges of the
        // board), as [left, top, right, bottom] quadruples in Flutter's
        // logical pixels; the app draws edge to edge, so they are window
        // coordinates.
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "otb/ui")
            .setMethodCallHandler { call, result ->
                if (call.method != "excludeGestures") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    val d = resources.displayMetrics.density
                    val v = (call.arguments as? List<*>)?.map { (it as Number).toDouble() * d } ?: emptyList()
                    window.decorView.systemGestureExclusionRects =
                        v.chunked(4).filter { it.size == 4 }.map {
                            Rect(it[0].toInt(), it[1].toInt(), it[2].toInt(), it[3].toInt())
                        }
                }
                result.success(null)
            }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "otb/core")
            .setMethodCallHandler { call, result ->
                val args = (call.arguments as? List<*>)?.toTypedArray() ?: emptyArray()
                (if (call.method == "sync_book") syncWorker else worker).execute {
                    try {
                        val bridge = Python.getInstance().getModule("otb_bridge")
                        val answer = bridge.callAttr(call.method, *args).toString()
                        ui.post { result.success(answer) }
                    } catch (e: Exception) {
                        // the details: Python's traceback, for the error log
                        ui.post { result.error("python", e.message, e.stackTraceToString().take(20000)) }
                    }
                }
            }
        // Sync Books' Google sign-in through Play Services: "available",
        // "authorize" (an access token for OTB's hidden Drive folder; shows
        // Google's sheet once, when interactive) and "clearToken".
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "otb/google")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "available" -> result.success(
                        GoogleApiAvailability.getInstance().isGooglePlayServicesAvailable(this) == ConnectionResult.SUCCESS
                    )
                    "authorize" -> authorize(call.arguments as? Boolean ?: true, result)
                    "clearToken" -> {
                        Identity.getAuthorizationClient(this)
                            .clearToken(ClearTokenRequest.builder().setToken(call.arguments as String).build())
                            .addOnCompleteListener { result.success(null) }
                    }
                    else -> result.notImplemented()
                }
            }
        // Crash reports (lib/diagnostics.dart): how the app ended before, the
        // device, and the report mail.
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "otb/diag")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "exitReasons" -> {
                        val since = (call.arguments as? Number)?.toLong() ?: 0L
                        reportWorker.execute {
                            val answer = try { exitReasons(since) } catch (e: Exception) { "[]" }
                            ui.post { result.success(answer) }
                        }
                    }
                    "device" -> result.success(
                        "${Build.MANUFACTURER} ${Build.MODEL}, Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})"
                    )
                    // for a problem report: all about the phone, Android's log
                    // of this app, its last ends, what its threads are doing
                    "details" -> reportWorker.execute {
                        val answer = JSONObject()
                        for ((name, read) in listOf<Pair<String, () -> Any>>(
                            "device" to ::deviceDetails,
                            "exits" to { exitReasons(0, all = true) },
                            "threads" to ::threads,
                            "logcat" to ::logcat,
                        )) {
                            answer.put(name, try { read() } catch (e: Exception) { "not available: $e" })
                        }
                        ui.post { result.success(answer.toString()) }
                    }
                    "zip" -> {
                        val a = call.arguments as List<*>
                        reportWorker.execute {
                            try {
                                zip(File(a[0] as String), File(a[1] as String))
                                val kept = keepReport(File(a[1] as String), a[2] as String)
                                ui.post { result.success(kept) }
                            } catch (e: Exception) {
                                ui.post { result.error("zip", e.message, null) }
                            }
                        }
                    }
                    "sendReport" -> {
                        val a = call.arguments as List<*>
                        result.success(sendReport(a[0] as String, a[1] as String, a[2] as String, a[3] as String))
                    }
                    else -> result.notImplemented()
                }
            }
    }

    /**
     * An access token for OTB's hidden folder in the user's Google Drive
     * (scope drive.appdata). Google's sheet asks the user once (only when
     * [interactive]; otherwise the answer is an error "consent"); later
     * the token comes without asking. null: the user cancelled.
     */
    private fun authorize(interactive: Boolean, result: MethodChannel.Result) {
        val request = AuthorizationRequest.builder()
            .setRequestedScopes(listOf(Scope("https://www.googleapis.com/auth/drive.appdata")))
            .build()
        Identity.getAuthorizationClient(this).authorize(request)
            .addOnSuccessListener { answer ->
                val pending = answer.pendingIntent
                if (!answer.hasResolution() || pending == null) {
                    result.success(answer.accessToken)
                } else if (!interactive) {
                    result.error("consent", "Sign in with Google first.", null)
                } else {
                    authorizing?.success(null)
                    authorizing = result
                    try {
                        startIntentSenderForResult(pending.intentSender, AUTHORIZE, null, 0, 0, 0, null)
                    } catch (e: Exception) {
                        authorizing = null
                        result.error("google", e.message, null)
                    }
                }
            }
            .addOnFailureListener { e -> result.error("google", e.message ?: "$e", null) }
    }

    @Deprecated("Google's sheet answers here")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode != AUTHORIZE) {
            super.onActivityResult(requestCode, resultCode, data)
            return
        }
        val result = authorizing ?: return
        authorizing = null
        try {
            result.success(Identity.getAuthorizationClient(this).getAuthorizationResultFromIntent(data).accessToken)
        } catch (e: ApiException) {
            result.success(null) // cancelled
        }
    }

    /**
     * A crash on the Java side writes its stack trace into the error log
     * (files/otb.log, as lib/diagnostics.dart) before the app ends: Android's
     * own record of a crash has no trace.
     */
    private fun logCrashes() {
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        if (previous is CrashLogger) return
        Thread.setDefaultUncaughtExceptionHandler(CrashLogger(File(filesDir, "otb.log"), previous))
    }

    private class CrashLogger(
        private val log: File,
        private val previous: Thread.UncaughtExceptionHandler?,
    ) : Thread.UncaughtExceptionHandler {
        override fun uncaughtException(thread: Thread, error: Throwable) {
            try {
                val time = java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS", java.util.Locale.ROOT).format(java.util.Date())
                log.appendText("$time  Crash in thread ${thread.name}: ${error.stackTraceToString().take(20000)}\n")
            } catch (e: Exception) {
                // the crash goes on as before
            }
            previous?.uncaughtException(thread, error)
        }
    }

    /**
     * Android's record of how the app's process ended (Android 11 and later):
     * crashes, native crashes and "not responding", newer than [since]
     * (milliseconds), as JSON. Native crashes and ANRs come with their trace.
     * [all]: every end, also closed by the user or for lack of memory.
     */
    private fun exitReasons(since: Long, all: Boolean = false): String {
        val list = JSONArray()
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return list.toString()
        val am = getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val names = mapOf(
            ApplicationExitInfo.REASON_CRASH to "crash",
            ApplicationExitInfo.REASON_CRASH_NATIVE to "native crash",
            ApplicationExitInfo.REASON_ANR to "not responding (ANR)",
        )
        for (exit in am.getHistoricalProcessExitReasons(packageName, 0, 10)) {
            val name = names[exit.reason] ?: if (all) "reason ${exit.reason}" else continue
            if (exit.timestamp <= since) continue
            val item = JSONObject()
                .put("time", exit.timestamp)
                .put("reason", name)
                .put("description", exit.description ?: "")
            if (all) {
                item.put("status", exit.status).put("importance", exit.importance)
                    .put("pss_kb", exit.pss).put("rss_kb", exit.rss)
            }
            if (exit.reason != ApplicationExitInfo.REASON_CRASH) {
                try {
                    exit.traceInputStream?.use {
                        val bytes = it.readBytes()
                        val trace = if (exit.reason == ApplicationExitInfo.REASON_CRASH_NATIVE) readable(bytes) else bytes.decodeToString()
                        item.put("trace", trace.take(60000))
                    }
                } catch (e: Exception) {
                    // no trace kept
                }
            }
            list.put(item)
        }
        return list.toString()
    }

    /** The phone, the screen, memory and storage, and how the app was installed. */
    private fun deviceDetails(): JSONObject {
        val memory = ActivityManager.MemoryInfo()
        (getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(memory)
        val power = getSystemService(Context.POWER_SERVICE) as PowerManager
        val info = packageManager.getPackageInfo(packageName, 0)
        val metrics = resources.displayMetrics
        val config = resources.configuration
        val runtime = Runtime.getRuntime()
        return JSONObject()
            .put("model", "${Build.MANUFACTURER} ${Build.MODEL} (${Build.DEVICE})")
            .put("android", "${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT}), patch ${Build.VERSION.SECURITY_PATCH}")
            .put("build", Build.DISPLAY)
            .put("abis", Build.SUPPORTED_ABIS.joinToString())
            .put("screen", "${metrics.widthPixels}x${metrics.heightPixels}, density ${metrics.densityDpi}")
            .put("font_scale", config.fontScale.toDouble())
            .put("locale", config.locales.toLanguageTags())
            .put("time_zone", java.util.TimeZone.getDefault().id)
            .put("memory_mb", "${memory.availMem shr 20} free of ${memory.totalMem shr 20}, low: ${memory.lowMemory}")
            .put("java_heap_mb", "${(runtime.totalMemory() - runtime.freeMemory()) shr 20} of ${runtime.maxMemory() shr 20}")
            .put("native_heap_mb", android.os.Debug.getNativeHeapAllocatedSize() shr 20)
            .put("storage_free_mb", filesDir.usableSpace shr 20)
            .put("power_save", power.isPowerSaveMode)
            .put("app_first_installed", java.util.Date(info.firstInstallTime).toString())
            .put("app_updated", java.util.Date(info.lastUpdateTime).toString())
            .put("process_runs_s", (SystemClock.elapsedRealtime() - Process.getStartElapsedRealtime()) / 1000)
            .put("phone_runs_s", SystemClock.elapsedRealtime() / 1000)
    }

    /** Where each thread is now: shows what a hanging app waits for. */
    private fun threads(): String = Thread.getAllStackTraces().entries
        .sortedBy { it.key.name }
        .joinToString("\n\n") { (thread, stack) ->
            "${thread.name} (${thread.state})\n" + stack.joinToString("\n") { "    at $it" }
        }

    /** Android's log of this app (an app gets only its own lines). */
    private fun logcat(): String {
        val process = ProcessBuilder("logcat", "-d", "-v", "threadtime", "-b", "main,system,crash", "-t", "5000")
            .redirectErrorStream(true).start()
        return process.inputStream.bufferedReader().use { it.readText() }
    }

    /** Packs all files in [folder] (and its folders) into [target]. */
    private fun zip(folder: File, target: File) {
        ZipOutputStream(target.outputStream().buffered()).use { out ->
            for (file in folder.walkTopDown().filter { it.isFile }) {
                out.putNextEntry(ZipEntry(file.relativeTo(folder).path))
                file.inputStream().use { it.copyTo(out) }
                out.closeEntry()
            }
        }
    }

    /**
     * Keeps a copy of the report as [name] where a computer connected for
     * debugging can fetch it (Android/data/<app>/files/reports), the last
     * five; its path. Only since Android 11: before, other apps could read it.
     */
    private fun keepReport(report: File, name: String): String? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return null
        return try {
            val folder = getExternalFilesDir("reports") ?: return null
            val copy = report.copyTo(File(folder, name), overwrite = true)
            folder.listFiles()?.sortedByDescending { it.lastModified() }?.drop(5)?.forEach { it.delete() }
            copy.path
        } catch (e: Exception) {
            null // the mail has the report
        }
    }

    /**
     * The readable parts of a native crash's trace (a binary "tombstone"
     * since Android 12): the runs of text, such as the signal, the libraries
     * and the function names in the backtrace, one per line.
     */
    private fun readable(bytes: ByteArray): String {
        val lines = StringBuilder()
        val run = StringBuilder()
        for (b in bytes) {
            val c = b.toInt() and 0xff
            if (c in 0x20..0x7e) {
                run.append(c.toChar())
            } else {
                if (run.length >= 6) lines.append(run).append('\n')
                run.setLength(0)
            }
        }
        if (run.length >= 6) lines.append(run).append('\n')
        return lines.toString()
    }

    /**
     * Opens a mail app with the report attached (a choice if there are
     * several); false without one. The mail apps are the ones that take a
     * mailto: link, asked by name: Android does not resolve a "send, mail
     * apps only" intent (with a selector) to them.
     */
    private fun sendReport(path: String, to: String, subject: String, body: String): Boolean {
        val uri = FileProvider.getUriForFile(this, "$packageName.diagnostics", File(path))
        fun send(app: String) = Intent(Intent.ACTION_SEND).apply {
            type = "application/zip"
            setPackage(app)
            putExtra(Intent.EXTRA_EMAIL, arrayOf(to))
            putExtra(Intent.EXTRA_SUBJECT, subject)
            putExtra(Intent.EXTRA_TEXT, body)
            putExtra(Intent.EXTRA_STREAM, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        val mailApps = packageManager
            .queryIntentActivities(Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:")), 0)
            .map { it.activityInfo.packageName }
            .distinct()
            .filter { packageManager.queryIntentActivities(send(it), 0).isNotEmpty() }
        if (mailApps.isEmpty()) return false
        val intent = if (mailApps.size == 1) {
            send(mailApps[0])
        } else {
            Intent.createChooser(send(mailApps[0]), "Send the report with").apply {
                putExtra(Intent.EXTRA_INITIAL_INTENTS, mailApps.drop(1).map { send(it) }.toTypedArray())
            }
        }
        return try {
            startActivity(intent)
            true
        } catch (e: ActivityNotFoundException) {
            false
        }
    }

    companion object {
        private const val AUTHORIZE = 4711
    }
}
