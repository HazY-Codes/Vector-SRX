// Host regression tests compiling real Main.kt, Startup.java, VectorStartup.kt,
// SystemServerHookers.kt, and ParasiticManagerSystemHooker.kt against lightweight stubs.
package org.matrix.vector.core

import android.app.ActivityThread
import android.os.IBinder
import android.os.ServiceManager
import de.robv.android.xposed.XposedInit
import java.net.URLClassLoader
import java.nio.file.Path
import org.matrix.vector.ParasiticManagerSystemHooker
import org.matrix.vector.Startup
import org.matrix.vector.impl.core.VectorStartup
import org.matrix.vector.impl.di.VectorBootstrap
import org.matrix.vector.impl.hookers.HandleSystemServerProcessHooker
import org.matrix.vector.impl.hooks.VectorHookBuilder
import org.matrix.vector.ipc.IFrameworkService
import org.matrix.vector.service.BridgeService
import org.matrix.vector.util.TestEventLog

private val BINDER: IBinder = object : IBinder {}

private fun checkAssert(condition: Boolean, message: String) {
    if (!condition) throw AssertionError(message)
}

private fun resetState() {
    val field = HandleSystemServerProcessHooker::class.java.getDeclaredField("systemServerCL")
    field.isAccessible = true
    field.set(null, null)
    HandleSystemServerProcessHooker.callback = null
    ParasiticManagerSystemHooker.resetForTest()
    VectorBootstrap.resetForTest()
    VectorHookBuilder.clear()
    ServiceManager.clear()
    TestEventLog.clear()
    XposedInit.startsSystemServer = false
    BridgeService.DefaultDaemon.preStartCalls = 0
    ActivityThread.current = ActivityThread()
}

private fun assertOrder(before: String, after: String, context: String) {
    val events = TestEventLog.events
    val idxBefore = events.indexOf(before)
    val idxAfter = events.indexOf(after)
    checkAssert(idxBefore >= 0, "$context: missing expected event '$before' in $events")
    checkAssert(idxAfter >= 0, "$context: missing expected event '$after' in $events")
    checkAssert(
        idxBefore < idxAfter,
        "$context: expected '$before' ($idxBefore) before '$after' ($idxAfter) in $events",
    )
}

fun main(args: Array<String>) {
    checkAssert(args.isNotEmpty(), "Expected server_classes path as args[0]")
    val serverDir = Path.of(args[0])
    val mainLoader = Main::class.java.classLoader!!
    val badLoader = URLClassLoader(emptyArray(), mainLoader)
    val realLoader = URLClassLoader(arrayOf(serverDir.toUri().toURL()), mainLoader)

    val realActivityBinder =
        realLoader.loadClass("com.android.server.TestActivityBinder").getDeclaredConstructor()
            .newInstance() as IBinder
    val badActivityBinder = object : IBinder {}

    val savedContextCL = Thread.currentThread().contextClassLoader
    try {
        // (a) Main.forkCommon(isSystem=true, isLateInject=true) runs Startup.initXposed BEFORE
        // initSystemServer AND BEFORE GrapheneDclHooker.start(), and selects realLoader over
        // a decoy Thread.currentThread().contextClassLoader.
        resetState()
        Thread.currentThread().contextClassLoader = badLoader
        ServiceManager.setService("activity", realActivityBinder)

        Main.forkCommon(
            isSystem = true,
            isLateInject = true,
            niceName = "system",
            appDir = null,
            binder = BINDER,
        )

        checkAssert(
            HandleSystemServerProcessHooker.systemServerCL === realLoader,
            "Late-inject forkCommon must resolve realLoader from ServiceManager, not decoy contextClassLoader",
        )
        assertOrder("VectorBootstrap.init", "GrapheneDclHooker.start", "forkCommon late-inject")
        assertOrder("VectorServiceClient.init", "GrapheneDclHooker.start", "forkCommon late-inject")
        assertOrder(
            "VectorServiceClient.init",
            "VectorDeopter.deoptSystemServerMethods",
            "forkCommon late-inject",
        )
        assertOrder(
            "XposedInit.loadLegacyModules",
            "VectorLifecycleManager.dispatchSystemServerStarting",
            "forkCommon late-inject",
        )
        assertOrder(
            "XposedInit.loadLegacyModules",
            "LegacyDelegateImpl.onSystemServerLoaded",
            "forkCommon late-inject",
        )
        checkAssert(
            VectorHookBuilder.hooksFor(
                    "com.android.server.wm.ActivityTaskSupervisor",
                    "resolveActivity",
                )
                .size == 1,
            "Late-inject forkCommon must install ParasiticManagerSystemHooker activity hook once",
        )
        checkAssert(
            VectorHookBuilder.hooksFor(
                    "com.android.server.wm.StartingSurfaceController",
                    "createSplashScreenStartingSurface",
                )
                .size == 1,
            "Late-inject forkCommon must install ParasiticManagerSystemHooker splash hook once",
        )

        // (b1) VectorStartup.bootstrap(isSystem=true, systemServerStarted=true) + Startup.bootstrapXposed(true)
        // selects ServiceManager.getService("activity").javaClass.classLoader over decoy contextClassLoader
        // and runs XposedInit.loadLegacyModules() BEFORE dispatchSystemServerLoaded.
        resetState()
        Thread.currentThread().contextClassLoader = badLoader
        ServiceManager.setService("activity", realActivityBinder)
        Startup.initXposed(true, "system", null, IFrameworkService.Stub.asInterface(BINDER))
        TestEventLog.clear()
        Startup.bootstrapXposed(true)

        checkAssert(
            HandleSystemServerProcessHooker.systemServerCL === realLoader,
            "VectorStartup.bootstrap must select real ServiceManager loader over decoy contextClassLoader",
        )
        assertOrder(
            "XposedInit.loadLegacyModules",
            "VectorLifecycleManager.dispatchSystemServerStarting",
            "Startup.bootstrapXposed(true)",
        )
        assertOrder(
            "XposedInit.loadLegacyModules",
            "LegacyDelegateImpl.onSystemServerLoaded",
            "Startup.bootstrapXposed(true)",
        )

        // (b2) BinderProxy / BootClassLoader poisoning guard:
        // If ServiceManager("activity") returns a binder whose classLoader CANNOT load
        // com.android.server.SystemServer, resolveSystemServerClassLoader must NOT poison
        // systemServerCL with badLoader and must fall back to contextClassLoader if it CAN load it.
        resetState()
        Thread.currentThread().contextClassLoader = realLoader
        ServiceManager.setService("activity", badActivityBinder)
        VectorStartup.bootstrap(isSystem = true, systemServerStarted = true)
        checkAssert(
            HandleSystemServerProcessHooker.systemServerCL === realLoader,
            "VectorStartup.bootstrap must reject bad activity binder loader and fall back to valid contextClassLoader",
        )

        // (d) Non-late Main.forkCommon(isSystem=true, isLateInject=false) must NOT eagerly call
        // initSystemServer and must still install cold-boot ZygoteInit hook and GrapheneDclHooker after initXposed.
        resetState()
        Thread.currentThread().contextClassLoader = realLoader
        ServiceManager.setService("activity", realActivityBinder)
        Main.forkCommon(
            isSystem = true,
            isLateInject = false,
            niceName = "system",
            appDir = null,
            binder = BINDER,
        )

        checkAssert(
            HandleSystemServerProcessHooker.systemServerCL == null,
            "Non-late forkCommon must NOT eagerly set systemServerCL",
        )
        checkAssert(
            "VectorDeopter.deoptSystemServerMethods" !in TestEventLog.events,
            "Non-late forkCommon must NOT call initSystemServer eagerly",
        )
        checkAssert(
            VectorHookBuilder.hooksFor(
                    "com.android.internal.os.ZygoteInit",
                    "handleSystemServerProcess",
                )
                .size == 1,
            "Non-late forkCommon must hook ZygoteInit.handleSystemServerProcess",
        )
        assertOrder("VectorServiceClient.init", "GrapheneDclHooker.start", "forkCommon non-late")
        assertOrder(
            "VectorBootstrap.init",
            "XposedInit.loadLegacyModules",
            "forkCommon non-late",
        )

        println("PASS Main & VectorStartup: late-inject ordering, ClassLoader selection, BinderProxy guard, and non-late behavior verified")
    } finally {
        Thread.currentThread().contextClassLoader = savedContextCL
    }
}
