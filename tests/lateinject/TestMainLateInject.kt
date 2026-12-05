// Host regression test for the late-injection fix in Main.forkCommon.
//
// Compiles the production Main.kt against host stubs and verifies that
// forkCommon(isSystem = true, isLateInject = true) drives
// HandleSystemServerProcessHooker.initSystemServer(cl, isLate = true), while
// forkCommon(isSystem = true, isLateInject = false) does not.
package org.matrix.vector.core

import android.os.IBinder
import org.matrix.vector.impl.hookers.HandleSystemServerProcessHooker
import java.lang.reflect.Field

private val BINDER: IBinder = object : IBinder {}

fun main() {
    var callbackCalled = false

    HandleSystemServerProcessHooker.callback =
        object : HandleSystemServerProcessHooker.Callback {
            override fun onSystemServerLoaded(classLoader: ClassLoader) {
                callbackCalled = true
            }
        }

    // Reset static state between runs so the early-return branch does not mask
    // whether initSystemServer was invoked. systemServerCL has a private setter.
    val field =
        HandleSystemServerProcessHooker::class.java.getDeclaredField("systemServerCL")
    field.isAccessible = true
    field.set(null, null)

    val cl = Thread.currentThread().contextClassLoader
    assert(cl != null) { "Context ClassLoader must be available on the host" }

    // Late injection path: forkCommon(isSystem=true, isLateInject=true) must
    // call initSystemServer(cl, isLate=true), which sets systemServerCL and
    // notifies the callback.
    callbackCalled = false
    Main.forkCommon(
        isSystem = true,
        isLateInject = true,
        niceName = "not-the-manager",
        appDir = null,
        binder = BINDER,
    )
    assert(callbackCalled) {
        "Late-injection forkCommon must notify the system-server callback"
    }
    assert(HandleSystemServerProcessHooker.systemServerCL === cl) {
        "Late-injection forkCommon must initialize the system-server ClassLoader"
    }

    // Non-late path: forkCommon(isSystem=true, isLateInject=false) must NOT
    // call initSystemServer, so the callback must not be notified again.
    callbackCalled = false
    Main.forkCommon(
        isSystem = true,
        isLateInject = false,
        niceName = "not-the-manager",
        appDir = null,
        binder = BINDER,
    )
    assert(!callbackCalled) {
        "Non-late forkCommon must not notify the system-server callback"
    }

    println("PASS Main: late-inject hook-init path verified")
}
