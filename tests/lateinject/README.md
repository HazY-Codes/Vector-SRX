# Late-Injection & Soft-Reboot Hook Host Tests

`run_tests.py` compiles production `Main.kt`, `Startup.java`, `VectorStartup.kt`, `SystemServerHookers.kt`, and `ParasiticManagerSystemHooker.kt` against minimal host stubs (`stubs/` and isolated `server/` fixtures) and runs regression mains (`kotlinc`, `javac`, `kotlin` required):

```bash
python3 tests/lateinject/run_tests.py
```

Covers:
1. `TestSystemServerHookers.kt`: verifies `HandleSystemServerProcessHooker.initSystemServer(cl, isLate = true)` and real `ParasiticManagerSystemHooker` retry on failure, install hooks exactly once across repeated soft-reboot re-notifications and concurrent calls, and never double-invoke `preStartManager()`.
2. `TestMainLateInject.kt`: verifies `Main.forkCommon(isSystem = true, isLateInject = true, ...)` runs `Startup.initXposed` before `GrapheneDclHooker.start()` and `initSystemServer`, loads legacy modules before `dispatchSystemServerLoaded`, prefers `ServiceManager.getService("activity").javaClass.classLoader` over a decoy `contextClassLoader` (with `BinderProxy` protection), and skips eager late init when `isLateInject = false`.
