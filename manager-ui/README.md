# Shared Manager UI Library (`:manager-ui`)

`:manager-ui` (`namespace = "org.matrix.vector.ui"`) is a backend-agnostic Android Jetpack Compose library module shared between Vector's `:manager` app and composite-build consumers such as LSPatch (`vector:manager-ui`).

## Architecture & Packages

All sources live under `src/main/kotlin/org/matrix/vector/ui/`:

* **Shared Chrome & Helpers (`org.matrix.vector.ui`)**: Fixed-height `PanelHeader`, shared preference/sheet rows (`ToggleRow`, `ChoiceRow`, `ScrollingLabel`, `SheetHeading`), `SharedSnackbarHost`, `LocalDialogLocalizer`, clipboard helpers (`copyToClipboard`), and pointer interaction modifiers (`watchSecondaryButton`, `contextClickable`).
* **Navigation (`org.matrix.vector.ui.navigation`)**: Navigation 3 (`androidx.navigation3`) back-stack controller (`Navigator`, `LocalNavigator`, `rememberNavigator`, `NavPanelStore`), adaptive `PanelBar` (`ShortNavigationBarItem` / `WideNavigationRailItem` with drag-to-reorder edit mode), and draggable `FloatingPanelNav`.
* **Theme (`org.matrix.vector.ui.theme`)**: `ThemeMode` (`System`, `Light`, `Dark`), CIE LCh tonal `SeedScheme` generator (default patina seed `SeedScheme.DEFAULT_SEED` plus presets), `toAmoled()`, and monospace typography (`Mono`).
* **Logs & Stack Traces (`org.matrix.vector.ui.logs`)**: Shared `LogsScreen` and `LogTraceScreen` for paging, filtering, searching, and copying framework/crash logs.
* **Module Store (`org.matrix.vector.ui.store`)**: Shared online repository browser and detail views (`RepoScreen`, `RepoDetailsScreen`, `StoreChannel`, `StoreEntry`).
* **Module Detection (`org.matrix.vector.ui.module`)**: Single-pass APK manifest parser (`ModuleDetection.inspect`, `ModuleManifest`, `RecommendedScope`) reading both modern (`META-INF/xposed/{java_init.list,scope.list,module.prop}`) and legacy (`xposedminversion`, `xposedscope`, `xposeddescription`, `swapLegacyFrameworkNames`) module metadata.
* **Networking (`org.matrix.vector.ui.net`)**: `HttpClientFactory.create` (initializes `OkHttp.initialize(context)` for parasitic runs without `androidx.startup` and configures a 16 MiB disk cache) paired with `VectorDns` (`NetworkSettings`, `DohStatus`) for DNS-over-HTTPS with system-resolver fallback.

## Shared String Resources

`src/main/res/values/` owns the shared localized string tables tracked in `crowdin.yml`:

* `strings_appearance.xml`
* `strings_language.xml`
* `strings_logs.xml`
* `strings_modules.xml`
* `strings_nav.xml`
* `strings_network.xml`
* `strings_store.xml`
* `strings_trace.xml`
