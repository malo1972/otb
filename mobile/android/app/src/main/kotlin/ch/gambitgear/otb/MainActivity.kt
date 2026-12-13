package ch.gambitgear.otb

import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.Executors

/**
 * Bridge between the Flutter UI and the Python book logic.
 * Every call on the "otb/core" channel runs the function of the same name in
 * otb_bridge.py, with the call's argument list; the function returns JSON text.
 */
class MainActivity : FlutterActivity() {
    // One worker thread: the Python book is not shared between threads.
    private val worker = Executors.newSingleThreadExecutor()
    private val ui = Handler(Looper.getMainLooper())

    // Hides Android's navigation buttons; a swipe up from the bottom edge
    // shows them for a moment. Again after every return to the app (the
    // file picker, for example), so it is set whenever the window gets focus.
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) hideNavigationBar()
    }

    private fun hideNavigationBar() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            window.insetsController?.let {
                it.hide(WindowInsets.Type.navigationBars())
                it.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility =
                View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
        }
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(this))
        }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "otb/core")
            .setMethodCallHandler { call, result ->
                val args = (call.arguments as? List<*>)?.toTypedArray() ?: emptyArray()
                worker.execute {
                    try {
                        val bridge = Python.getInstance().getModule("otb_bridge")
                        val answer = bridge.callAttr(call.method, *args).toString()
                        ui.post { result.success(answer) }
                    } catch (e: Exception) {
                        ui.post { result.error("python", e.message, null) }
                    }
                }
            }
    }
}
