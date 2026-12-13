// Host-test stubs for io.github.libxposed.api referenced by SystemServerHookers.kt and ParasiticManagerSystemHooker.kt.
package io.github.libxposed.api

interface XposedInterface {
    interface Hooker {
        fun intercept(chain: Chain): Any?
    }

    interface Chain {
        val args: Array<Any?>
        val thisObject: Any?
        fun proceed(): Any?
    }
}
