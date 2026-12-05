// Host-test stubs for io.github.libxposed.api referenced by SystemServerHookers.kt.
package io.github.libxposed.api

interface XposedInterface {
    interface Hooker {
        fun intercept(chain: Chain): Any?
    }
    interface Chain {
        fun proceed(): Any?
    }
}
