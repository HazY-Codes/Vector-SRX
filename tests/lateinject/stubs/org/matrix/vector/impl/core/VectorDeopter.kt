// Host-test stub for org.matrix.vector.impl.core.VectorDeopter referenced by VectorStartup.kt and SystemServerHookers.kt.
package org.matrix.vector.impl.core

import org.matrix.vector.util.TestEventLog

object VectorDeopter {
    fun deoptBootMethods() {
        TestEventLog.record("VectorDeopter.deoptBootMethods")
    }

    fun deoptSystemServerMethods(classLoader: ClassLoader) {
        TestEventLog.record("VectorDeopter.deoptSystemServerMethods")
    }
}
