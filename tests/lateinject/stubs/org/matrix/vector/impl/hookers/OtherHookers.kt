// Host-test stubs for sibling hookers in org.matrix.vector.impl.hookers referenced by VectorStartup.kt.
package org.matrix.vector.impl.hookers

import io.github.libxposed.api.XposedInterface

object CrashDumpHooker : XposedInterface.Hooker {
    override fun intercept(chain: XposedInterface.Chain): Any? = chain.proceed()
}

object DexTrustHooker : XposedInterface.Hooker {
    override fun intercept(chain: XposedInterface.Chain): Any? = chain.proceed()
}

object LoadedApkCtorHooker : XposedInterface.Hooker {
    override fun intercept(chain: XposedInterface.Chain): Any? = chain.proceed()
}

object LoadedApkCreateAppFactoryHooker : XposedInterface.Hooker {
    override fun intercept(chain: XposedInterface.Chain): Any? = chain.proceed()
}

object LoadedApkCreateCLHooker : XposedInterface.Hooker {
    override fun intercept(chain: XposedInterface.Chain): Any? = chain.proceed()
}

object AppAttachHooker : XposedInterface.Hooker {
    override fun intercept(chain: XposedInterface.Chain): Any? = chain.proceed()
}

internal object LoadedApkTracker {
    val activeApks: MutableSet<Any> = mutableSetOf()
}
