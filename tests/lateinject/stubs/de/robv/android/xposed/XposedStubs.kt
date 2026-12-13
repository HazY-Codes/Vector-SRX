// Host-test stubs for de.robv.android.xposed referenced by Startup.java.
package de.robv.android.xposed

import org.matrix.vector.util.TestEventLog

object XposedBridge {
    @JvmStatic
    fun initXResources() {
        TestEventLog.record("XposedBridge.initXResources")
    }
}

object XposedInit {
    @JvmField var startsSystemServer: Boolean = false

    @JvmStatic
    fun loadLegacyModules() {
        TestEventLog.record("XposedInit.loadLegacyModules")
    }

    @JvmStatic
    fun loadModules(activityThread: Any) {
        TestEventLog.record("XposedInit.loadModules")
    }
}
