// Host-test stub for org.matrix.vector.impl.core.VectorServiceClient referenced by Main.kt and VectorStartup.kt.
package org.matrix.vector.impl.core

import org.matrix.vector.util.TestEventLog

object VectorServiceClient {
    var isLogMuted: Boolean = false

    @JvmStatic
    fun init(service: Any?, processName: String) {
        TestEventLog.record("VectorServiceClient.init")
    }
}
