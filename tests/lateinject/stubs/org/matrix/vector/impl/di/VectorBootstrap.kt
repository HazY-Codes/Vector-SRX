// Host-test stub for org.matrix.vector.impl.di.VectorBootstrap referenced by SystemServerHookers.kt.
package org.matrix.vector.impl.di

interface LegacyDelegate {
    fun onSystemServerLoaded(classLoader: ClassLoader)
}

object VectorBootstrap {
    fun withLegacy(block: (LegacyDelegate) -> Unit) {
        block(object : LegacyDelegate {
            override fun onSystemServerLoaded(classLoader: ClassLoader) {}
        })
    }
}
