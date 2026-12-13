// Host-test stub for org.matrix.vector.legacy.LegacyDelegateImpl referenced by Startup.java.
package org.matrix.vector.legacy

import de.robv.android.xposed.XposedInit
import org.matrix.vector.impl.di.LegacyFrameworkDelegate
import org.matrix.vector.util.TestEventLog

class LegacyDelegateImpl : LegacyFrameworkDelegate {
    override fun loadModules(activityThread: Any) {
        TestEventLog.record("LegacyDelegateImpl.loadModules")
        XposedInit.loadModules(activityThread)
    }

    override fun onSystemServerLoaded(classLoader: ClassLoader) {
        TestEventLog.record("LegacyDelegateImpl.onSystemServerLoaded")
    }
}
