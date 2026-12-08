// Isolated system_server window-manager fixture classes for ParasiticManagerSystemHooker tests.
package com.android.server.wm

import android.content.Intent
import android.content.pm.ActivityInfo

class ActivityTaskSupervisor {
    fun resolveActivity(intent: Intent?): Any? = null
}

class StartingSurfaceController {
    fun createSplashScreenStartingSurface(record: Any?): Any? = null
}

class ActivityRecord {
    @JvmField var info: ActivityInfo = ActivityInfo()

    fun showStartingWindow() {}
}
