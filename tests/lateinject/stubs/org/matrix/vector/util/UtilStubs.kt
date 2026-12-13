// Host-test stubs for org.matrix.vector.util referenced by Main.kt, Startup.java, VectorStartup.kt, and ParasiticManagerSystemHooker.kt.
package org.matrix.vector.util

object TestEventLog {
    val events = mutableListOf<String>()

    fun record(event: String) {
        events.add(event)
    }

    fun clear() {
        events.clear()
    }
}

object Log {
    var muted: Boolean = false
}

object Utils {
    @JvmStatic fun logD(msg: String) {}
    @JvmStatic fun logI(msg: String) {}
    @JvmStatic fun logW(msg: String) {}
    @JvmStatic fun logE(msg: String, t: Throwable? = null) {}
    @JvmStatic fun logV(msg: String) {}
}
