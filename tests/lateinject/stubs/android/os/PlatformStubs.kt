// Host-test stubs for android.os referenced by Main.kt, VectorStartup.kt, and ParasiticManagerSystemHooker.kt.
package android.os

interface IBinder

object Process {
    @JvmStatic fun myUid(): Int = 1000
}

object Build {
    object VERSION {
        @JvmField var SDK_INT: Int = VERSION_CODES.UPSIDE_DOWN_CAKE
    }

    object VERSION_CODES {
        const val P = 28
        const val Q = 29
        const val S = 31
        const val UPSIDE_DOWN_CAKE = 34
    }
}

object ServiceManager {
    private val services = mutableMapOf<String, IBinder?>()

    @JvmStatic
    fun getService(name: String): IBinder? = services[name]

    @JvmStatic
    fun setService(name: String, binder: IBinder?) {
        if (binder == null) {
            services.remove(name)
        } else {
            services[name] = binder
        }
    }

    @JvmStatic
    fun clear() {
        services.clear()
    }
}
