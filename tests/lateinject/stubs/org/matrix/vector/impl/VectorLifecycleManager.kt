// Host-test stub for org.matrix.vector.impl.VectorLifecycleManager referenced by SystemServerHookers.kt.
package org.matrix.vector.impl

import org.matrix.vector.util.TestEventLog

object VectorLifecycleManager {
    fun dispatchSystemServerStarting(classLoader: ClassLoader) {
        TestEventLog.record("VectorLifecycleManager.dispatchSystemServerStarting")
    }
}
