// Host-test stubs for android.app referenced by VectorStartup.kt.
package android.app

class ActivityThread {
    fun attach(system: Boolean) {}

    companion object {
        @Volatile var current: Any? = ActivityThread()

        @JvmStatic
        fun currentActivityThread(): Any? = current
    }
}

class LoadedApk {
    fun createAppFactory() {}
    fun createOrUpdateClassLoaderLocked(addedPaths: List<String>?) {}
}
