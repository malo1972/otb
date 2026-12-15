package ch.gambitgear.otb

import android.os.Build
import android.os.Handler
import android.os.Looper
import android.graphics.Rect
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

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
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
