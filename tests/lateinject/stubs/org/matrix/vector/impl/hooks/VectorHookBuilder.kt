// Host-test stub for org.matrix.vector.impl.hooks.VectorHookBuilder referenced by VectorStartup.kt, SystemServerHookers.kt, and ParasiticManagerSystemHooker.kt.
package org.matrix.vector.impl.hooks

import io.github.libxposed.api.XposedInterface
import java.lang.reflect.Executable

class VectorHookBuilder(private val member: Any?) {
    fun intercept(hooker: XposedInterface.Hooker) {
        record(hooker)
    }

    fun intercept(callback: (XposedInterface.Chain) -> Any?) {
        record(
            object : XposedInterface.Hooker {
                override fun intercept(chain: XposedInterface.Chain): Any? = callback(chain)
            }
        )
    }

    private fun record(hooker: XposedInterface.Hooker) {
        val key =
            (member as? Executable)?.let { "${it.declaringClass.name}#${it.name}" }
                ?: member.toString()
        synchronized(installed) {
            installed.getOrPut(key) { mutableListOf() }.add(hooker)
        }
    }

    companion object {
        private val installed = linkedMapOf<String, MutableList<XposedInterface.Hooker>>()

        fun clear() {
            synchronized(installed) {
                installed.clear()
            }
        }

        fun hooksFor(className: String, methodName: String): List<XposedInterface.Hooker> =
            synchronized(installed) {
                installed["$className#$methodName"]?.toList().orEmpty()
            }
    }
}
