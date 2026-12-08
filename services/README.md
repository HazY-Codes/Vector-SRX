# Vector IPC Services (`services/`)

The `services/` directory defines the AIDL interface contracts and vendored `libxposed` service bindings shared across `:daemon`, `:zygisk`, `:xposed`, and `:manager`.

## Gradle Subprojects

### `:services:daemon-service`
* **Namespace:** `org.matrix.vector.daemonservice`
* **Purpose:** Compiles the internal IPC contracts between `vectord`, the Zygisk/framework runtime, and injected processes (`src/main/aidl/org/matrix/vector/ipc/`), along with the vendored `libxposed` service layer (`services/libxposed/service/src/main` and `services/libxposed/interface/src/main/aidl`).
* **Key AIDL Contracts:**
  * `IVectorDaemon.aidl`: Pushed into `system_server` via the Zygisk JNI trap (`attachProcess`, `dispatchSystemServerContext`, `preStartManager`, `reconnectSystemModule`).
  * `IFrameworkService.aidl`: Process-authenticated service returned to injected processes (`isLogMuted`, `getLegacyModules`, `getModules`, `getPrefsPath`, `openManagerApk`, `requestManagerService`, `attachProcessChannel`).
  * `IProcessChannel.aidl`, `IHotReloadOutcomeReceiver.aidl`, `HotReloadOutcome.aidl`: Oneway daemon-to-process API 102 hot-reload dispatch and asynchronous outcome reporting.
  * `IModuleService.aidl`, `IRemotePreferenceCallback.aidl`: Read-only remote preference and file access for injected processes plus live preference-diff callbacks.
  * `LoadedModule.aidl`, `ModuleCode.aidl`: In-memory module payload (`SharedMemory` DEX descriptors, entry classes, `autoHotReload`, `exceptionPassthrough`, and `nativeLibraryDir`).
* **Dependencies:** `compileOnly` on `androidx.annotation`, `libxposed-annotation`, and `:hiddenapi:stubs`.

### `:services:manager-service`
* **Namespace:** `org.matrix.vector.managerservice`
* **Purpose:** Compiles the privileged AIDL contract between `vectord` and `:manager` (`src/main/aidl/org/matrix/vector/ipc/`). Because `:manager` can be installed standalone and outlive a module flash, `IManagerService` declares `PROTOCOL_VERSION` (checked via transaction-zero `getProtocolVersion()`) alongside `IBinder.getInterfaceDescriptor()` validation.
* **Key AIDL Contracts:**
  * `IManagerService.aidl`: Management operations (`PROTOCOL_VERSION = 4`), `ROOT_*` implementation constants, `ALL_USERS`, module/scope/log/settings APIs, `installFrameworkZip`, and `getManagerApk`.
  * `IFrameworkInstallReceiver.aidl`: Oneway streaming zip installer callback (`onLine`, `onFinished`, `INSTALL_NO_*` sentinels).
  * `DeviceUser.aidl`, `ScopeEntry.aidl`, `ModuleLoadFailure.aidl`: IPC parcelables decoupling the manager UI from hidden Android framework types.
* **Dependencies:** `api(libs.rikkax.parcelablelist)`.

## Vendored `services/libxposed/`

Contains the upstream `libxposed/service` (`102.0.1`, API 102, Apache License 2.0 — see `services/libxposed/README.md`), including `IXposedService.aidl`, `XposedServiceHelper`, and the Direct Boot aware `XposedProvider` (`android:directBootAware="true"`).
