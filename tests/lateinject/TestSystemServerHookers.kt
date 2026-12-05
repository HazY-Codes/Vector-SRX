// Host regression test for the soft-reboot callback re-notification fix in
// HandleSystemServerProcessHooker.initSystemServer.
//
// Compiles the production SystemServerHookers.kt against host stubs and
// verifies that a second call to initSystemServer (soft-reboot re-injection)
// still notifies the callback, so hookActivityResolution is re-confirmed active.
package org.matrix.vector.impl.hookers

fun main() {
    var callbackCalled = false

    HandleSystemServerProcessHooker.callback =
        object : HandleSystemServerProcessHooker.Callback {
            override fun onSystemServerLoaded(classLoader: ClassLoader) {
                callbackCalled = true
            }
        }

    val cl = Thread.currentThread().contextClassLoader

    // First call simulates cold-boot late injection: systemServerCL is null,
    // so initSystemServer sets it and skips the Class.forName bootstrap hook
    // (isLate = true). It must notify the callback.
    HandleSystemServerProcessHooker.initSystemServer(cl, isLate = true)
    assert(callbackCalled) {
        "First late-injection initSystemServer call must notify the callback"
    }
    assert(HandleSystemServerProcessHooker.systemServerCL === cl) {
        "systemServerCL must be set on first initialization"
    }

    // Second call simulates soft-reboot re-injection: systemServerCL is already
    // set, so the early-return branch runs. The fix makes it re-notify the
    // callback so hookActivityResolution is re-confirmed active.
    callbackCalled = false
    HandleSystemServerProcessHooker.initSystemServer(cl, isLate = true)
    assert(callbackCalled) {
        "Soft-reboot re-injection must re-notify the callback (the fix under test)"
    }
    assert(HandleSystemServerProcessHooker.systemServerCL === cl) {
        "systemServerCL must not be reset on soft-reboot re-injection"
    }

    println("PASS SystemServerHookers: soft-reboot callback re-notification verified")
}
