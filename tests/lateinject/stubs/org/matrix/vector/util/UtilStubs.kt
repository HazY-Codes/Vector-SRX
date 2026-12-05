// Host-test stubs for org.matrix.vector.util referenced by Main.kt.
package org.matrix.vector.util

object Log {
    var muted: Boolean = false
}

object Utils {
    fun logI(msg: String) {}
    fun logW(msg: String) {}
    fun logE(msg: String, t: Throwable? = null) {}
    fun logV(msg: String) {}
}
