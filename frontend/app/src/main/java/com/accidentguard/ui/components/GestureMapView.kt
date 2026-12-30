package com.accidentguard.ui.components

import android.content.Context
import android.view.MotionEvent
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import org.osmdroid.config.Configuration
import org.osmdroid.tileprovider.tilesource.TileSourceFactory
import org.osmdroid.views.MapView

internal class GestureMapView(context: Context) : MapView(context) {
    val camera = MapCameraPolicy()
    var onExplore: (() -> Unit)? = null

    init {
        setTileSource(TileSourceFactory.MAPNIK)
        // OsmDroid creates a new gesture controller on every call. Configure it once.
        setMultiTouchControls(true)
        setDestroyMode(false) // Compose owns final disposal, including temporary detach/reattach.
    }

    override fun dispatchTouchEvent(event: MotionEvent): Boolean {
        val action = event.actionMasked
        if (action == MotionEvent.ACTION_DOWN) {
            // AndroidViewHolder forwards this to Compose before a scroll parent takes MOVE.
            parent?.requestDisallowInterceptTouchEvent(true)
            camera.exploring = true
            onExplore?.invoke()
        }
        // MapView implements gestures in dispatchTouchEvent, not onTouchEvent.
        val handled = super.dispatchTouchEvent(event)
        if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL ||
            (action == MotionEvent.ACTION_DOWN && !handled)) {
            parent?.requestDisallowInterceptTouchEvent(false)
        }
        return handled
    }
}

@Composable
internal fun rememberGestureMapView(): GestureMapView {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val map = remember(context) {
        Configuration.getInstance().load(context, context.getSharedPreferences("osmdroid", Context.MODE_PRIVATE))
        Configuration.getInstance().userAgentValue = context.packageName
        GestureMapView(context)
    }
    DisposableEffect(map, owner) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_RESUME -> map.onResume()
                Lifecycle.Event.ON_PAUSE -> map.onPause()
                else -> Unit
            }
        }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer) }
    }
    DisposableEffect(map) {
        onDispose { map.onDetach() }
    }
    return map
}
