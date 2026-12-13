# Hidden Android API Stubs & Bridge (`hiddenapi/`)

The `hiddenapi/` directory isolates compile-time declarations of private/non-SDK Android framework APIs from the runtime wrapper helpers used by `:daemon`, `:xposed`, and `:zygisk`.

## Gradle Subprojects

### `:hiddenapi:stubs`
* **Plugin:** `java-library` (inherits Java 21 source/target compatibility from root `build.gradle.kts`).
* **Packaging:** `compileOnly` everywhere — never packaged into APKs or framework DEXs; resolved against Android's bootclasspath at runtime.
* **Contents (`src/main/java/`):** Minimal stub declarations (`throw new UnsupportedOperationException(...)` / `RuntimeException(...)`) for hidden platform classes and Binder interfaces, including `android.app.{ActivityThread,IActivityManager,IApplicationThread}`, `android.content.IContentProvider`, `android.content.pm.{IPackageManager,ParceledListSlice,UserInfo}`, `android.content.res.ResourcesImpl`, and `android.os.{IClientCallback,IServiceCallback,IUserManager,ServiceManager,SystemProperties}`.

### `:hiddenapi:bridge`
* **Plugin:** `java-library` (`compileOnly(projects.hiddenapi.stubs)`).
* **Packaging:** Included as an `implementation` dependency by `:daemon`, `:xposed`, and `:zygisk`.
* **Contents (`src/main/java/hidden/HiddenApiBridge.java`):** Typed Java wrappers around hidden framework methods, fields, and constants so callers do not directly reference hidden signatures across SDK boundaries:
  * `AssetManager_addAssetPath`, `Resources_setImpl`, `Resources_getCompatibilityInfo`
  * `Binder_allowBlocking`, `Context_getActivityToken`, `UserHandle`
  * `ApplicationInfo` hidden field getters/setters (`credentialProtectedDataDir`, `resourceDirs`, `overlayPaths` on API 31+)
  * `Os_ioctlInt` handling API 27 (`MutableInt`), API 28–30 (`Int32Ref`), and API 31+ overloads
  * `ActivityManager` `UID_OBSERVER_*` and `PROCESS_STATE_UNKNOWN` constants
