// Host-test stub for org.matrix.vector.impl.di.VectorBootstrap referenced by Startup.java, VectorStartup.kt, and SystemServerHookers.kt.
package org.matrix.vector.impl.di

import org.matrix.vector.util.TestEventLog

interface LegacyFrameworkDelegate {
    fun loadModules(activityThread: Any)
    fun onSystemServerLoaded(classLoader: ClassLoader)
}

object VectorBootstrap {
    @Volatile
    var delegate: LegacyFrameworkDelegate? = null
        private set

    fun init(frameworkDelegate: LegacyFrameworkDelegate) {
        TestEventLog.record("VectorBootstrap.init")
        delegate = frameworkDelegate
    }

    fun resetForTest() {
        delegate = null
    }

    inline fun withLegacy(block: (LegacyFrameworkDelegate) -> Unit) {
        delegate?.let(block)
    }
}
