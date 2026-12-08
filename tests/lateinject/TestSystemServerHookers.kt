// Host regression tests for HandleSystemServerProcessHooker.initSystemServer and
// ParasiticManagerSystemHooker idempotency, retry-on-failure, and concurrency guards.
package org.matrix.vector.impl.hookers

import android.content.Intent
import android.content.pm.ActivityInfo
import io.github.libxposed.api.XposedInterface
import java.net.URLClassLoader
import java.nio.file.Files
import java.nio.file.Path
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import org.matrix.vector.BuildConfig
import org.matrix.vector.ParasiticManagerSystemHooker
import org.matrix.vector.impl.hooks.VectorHookBuilder
import org.matrix.vector.service.BridgeService

private fun checkAssert(condition: Boolean, message: String) {
    if (!condition) throw AssertionError(message)
}

private fun resetSystemServerCL() {
    val field = HandleSystemServerProcessHooker::class.java.getDeclaredField("systemServerCL")
    field.isAccessible = true
    field.set(null, null)
}

private class FilteredServerClassLoader(
    private val serverDir: Path,
    parent: ClassLoader,
    private val blockedClasses: Set<String>,
) : ClassLoader(parent) {
    override fun loadClass(name: String, resolve: Boolean): Class<*> {
        synchronized(getClassLoadingLock(name)) {
            findLoadedClass(name)?.let { return it }
            if (name in blockedClasses) {
                throw ClassNotFoundException(name)
            }
            if (name.startsWith("com.android.server.")) {
                val classFile = serverDir.resolve(name.replace('.', '/') + ".class")
                if (!Files.isRegularFile(classFile)) {
                    throw ClassNotFoundException(name)
                }
                val bytes = Files.readAllBytes(classFile)
                val cls = defineClass(name, bytes, 0, bytes.size)
                if (resolve) resolveClass(cls)
                return cls
            }
            return super.loadClass(name, resolve)
        }
    }
}

fun main(args: Array<String>) {
    checkAssert(args.isNotEmpty(), "Expected server_classes path as args[0]")
    val serverDir = Path.of(args[0])
    val mainLoader = HandleSystemServerProcessHooker::class.java.classLoader!!
    val badLoader = URLClassLoader(emptyArray(), mainLoader)
    val realLoader = URLClassLoader(arrayOf(serverDir.toUri().toURL()), mainLoader)
    val partialLoader =
        FilteredServerClassLoader(
            serverDir = serverDir,
            parent = mainLoader,
            blockedClasses = setOf("com.android.server.wm.StartingSurfaceController"),
        )

    // 1. Custom callback re-notification across soft-reboot re-injection
    resetSystemServerCL()
    var callbackCalls = 0
    HandleSystemServerProcessHooker.callback =
        object : HandleSystemServerProcessHooker.Callback {
            override fun onSystemServerLoaded(classLoader: ClassLoader) {
                callbackCalls++
            }
        }

    HandleSystemServerProcessHooker.initSystemServer(realLoader, isLate = true)
    checkAssert(callbackCalls == 1, "First initSystemServer call must notify callback once")
    checkAssert(
        HandleSystemServerProcessHooker.systemServerCL === realLoader,
        "systemServerCL must be set on first initialization",
    )

    HandleSystemServerProcessHooker.initSystemServer(realLoader, isLate = true)
    checkAssert(
        callbackCalls == 2,
        "Soft-reboot re-injection must re-notify callback on second initSystemServer call",
    )
    checkAssert(
        HandleSystemServerProcessHooker.systemServerCL === realLoader,
        "systemServerCL must stay realLoader on re-notification",
    )

    // 2. Real ParasiticManagerSystemHooker retry-on-failure + strict idempotency
    resetSystemServerCL()
    ParasiticManagerSystemHooker.resetForTest()
    VectorHookBuilder.clear()
    BridgeService.DefaultDaemon.preStartCalls = 0
    ParasiticManagerSystemHooker.start()

    // First attempt with badLoader: both hooks fail, neither flag should latch.
    HandleSystemServerProcessHooker.initSystemServer(badLoader, isLate = true)
    checkAssert(
        VectorHookBuilder.hooksFor("com.android.server.wm.ActivityTaskSupervisor", "resolveActivity")
            .isEmpty(),
        "Activity resolution hook must not be installed from badLoader",
    )
    checkAssert(
        VectorHookBuilder.hooksFor(
                "com.android.server.wm.StartingSurfaceController",
                "createSplashScreenStartingSurface",
            )
            .isEmpty(),
        "Splash screen hook must not be installed from badLoader",
    )

    // Second attempt with partialLoader: activity resolution succeeds, splash screen still fails.
    HandleSystemServerProcessHooker.initSystemServer(partialLoader, isLate = true)
    checkAssert(
        VectorHookBuilder.hooksFor("com.android.server.wm.ActivityTaskSupervisor", "resolveActivity")
            .size == 1,
        "Activity resolution hook must install cleanly on retry",
    )
    checkAssert(
        VectorHookBuilder.hooksFor(
                "com.android.server.wm.StartingSurfaceController",
                "createSplashScreenStartingSurface",
            )
            .isEmpty(),
        "Splash screen hook must still fail when StartingSurfaceController is missing",
    )

    // Third attempt with realLoader: activity resolution stays 1 (not duplicated), splash retries & succeeds!
    HandleSystemServerProcessHooker.initSystemServer(realLoader, isLate = true)
    checkAssert(
        VectorHookBuilder.hooksFor("com.android.server.wm.ActivityTaskSupervisor", "resolveActivity")
            .size == 1,
        "Activity resolution hook must NOT duplicate on re-notification",
    )
    checkAssert(
        VectorHookBuilder.hooksFor(
                "com.android.server.wm.StartingSurfaceController",
                "createSplashScreenStartingSurface",
            )
            .size == 1,
        "Splash screen hook must retry and install once realLoader is available",
    )

    // Fourth & fifth calls on realLoader: zero duplicate hooks.
    HandleSystemServerProcessHooker.initSystemServer(realLoader, isLate = true)
    HandleSystemServerProcessHooker.initSystemServer(realLoader, isLate = true)
    val resolveHooks =
        VectorHookBuilder.hooksFor("com.android.server.wm.ActivityTaskSupervisor", "resolveActivity")
    val splashHooks =
        VectorHookBuilder.hooksFor(
            "com.android.server.wm.StartingSurfaceController",
            "createSplashScreenStartingSurface",
        )
    checkAssert(resolveHooks.size == 1, "Repeated re-notifications must keep 1 resolveActivity hook")
    checkAssert(splashHooks.size == 1, "Repeated re-notifications must keep 1 splash screen hook")

    // Verify invoking the installed resolveActivity hook calls preStartManager() exactly once.
    val launchIntent = Intent().addCategory("${BuildConfig.ManagerPackageName}.LAUNCH_MANAGER")
    val originalInfo = ActivityInfo().apply { packageName = BuildConfig.InjectedPackageName }
    val resolveResult =
        resolveHooks.single().intercept(
            object : XposedInterface.Chain {
                override val args: Array<Any?> = arrayOf(launchIntent)
                override val thisObject: Any? = null
                override fun proceed(): Any = originalInfo
            }
        )
    val redirected = resolveResult as? ActivityInfo
    checkAssert(redirected != null, "resolveActivity hook must return redirected ActivityInfo")
    checkAssert(
        redirected!!.processName == BuildConfig.ManagerPackageName,
        "Redirected ActivityInfo must target ManagerPackageName",
    )
    checkAssert(
        BridgeService.DefaultDaemon.preStartCalls == 1,
        "preStartManager() must be called exactly once, got ${BridgeService.DefaultDaemon.preStartCalls}",
    )

    // Verify splash screen suppression hook returns null for the manager process.
    val recordCls = realLoader.loadClass("com.android.server.wm.ActivityRecord")
    val recordObj = recordCls.getDeclaredConstructor().newInstance()
    recordCls.getDeclaredField("info").set(
        recordObj,
        ActivityInfo().apply { processName = BuildConfig.ManagerPackageName },
    )
    var proceeded = false
    val splashResult =
        splashHooks.single().intercept(
            object : XposedInterface.Chain {
                override val args: Array<Any?> = arrayOf(recordObj)
                override val thisObject: Any? = null
                override fun proceed(): Any {
                    proceeded = true
                    return Unit
                }
            }
        )
    checkAssert(splashResult == null && !proceeded, "Splash screen hook must suppress manager splash")

    // 3. Concurrency safety: simultaneous calls after reset must still install each hook once.
    ParasiticManagerSystemHooker.resetForTest()
    VectorHookBuilder.clear()
    val hooker = ParasiticManagerSystemHooker()
    val threads = 8
    val startLatch = CountDownLatch(1)
    val doneLatch = CountDownLatch(threads)
    val pool = Executors.newFixedThreadPool(threads)
    try {
        repeat(threads) {
            pool.execute {
                try {
                    startLatch.await()
                    hooker.onSystemServerLoaded(realLoader)
                } finally {
                    doneLatch.countDown()
                }
            }
        }
        startLatch.countDown()
        doneLatch.await()
    } finally {
        pool.shutdownNow()
    }
    checkAssert(
        VectorHookBuilder.hooksFor("com.android.server.wm.ActivityTaskSupervisor", "resolveActivity")
            .size == 1,
        "Concurrent onSystemServerLoaded calls must install resolveActivity hook exactly once",
    )
    checkAssert(
        VectorHookBuilder.hooksFor(
                "com.android.server.wm.StartingSurfaceController",
                "createSplashScreenStartingSurface",
            )
            .size == 1,
        "Concurrent onSystemServerLoaded calls must install splash hook exactly once",
    )

    println("PASS SystemServerHookers: re-notification, retry-on-failure, idempotency, and concurrency verified")
}
