// Host-test stub for org.matrix.vector.GrapheneDclHooker referenced by Main.kt.
package org.matrix.vector

import org.matrix.vector.util.TestEventLog

object GrapheneDclHooker {
    @JvmStatic
    fun start() {
        TestEventLog.record("GrapheneDclHooker.start")
    }
}
