/**
 * Vector-SRX KernelSU / APatch / WebUI-X Controller
 * Security invariants:
 *   - Zero HTML string injection (DOM built solely with createElement + textContent)
 *   - Zero dynamic code evaluation
 *   - Strict package / scope allowlist validation + POSIX single-quote shell escaping
 *   - Safe to require() in Node.js unit tests without a browser DOM
 */
(function (global) {
  "use strict";

  const MODULE_DIR = "/data/adb/modules/zygisk_vector";
  const CLI_PATH = `${MODULE_DIR}/cli`;
  const MODULE_PROP_PATH = `${MODULE_DIR}/module.prop`;
  const ACTION_SH_PATH = `${MODULE_DIR}/action.sh`;
  const SOFT_REBOOT_SH_PATH = `${MODULE_DIR}/emulated-soft-reboot.sh`;
  const SERVICE_SH_PATH = `${MODULE_DIR}/service.sh`;
  const BOOT_LOG_PATH = "/data/adb/lspd/daemon_boot.log";
  const VECTOR_DATA_DIR = "/data/adb/vector";
  const ASSISTANT_PRIMARY_FLAG = `${VECTOR_DATA_DIR}/assistant`;
  const ASSISTANT_LEGACY_FLAG = `${MODULE_DIR}/assistant`;
  const BACKUP_DB_PATH = `${VECTOR_DATA_DIR}/backup.db`;

  const PKG_ALLOWLIST_RE = /^[A-Za-z0-9._]+$/;
  const SCOPE_TARGET_ALLOWLIST_RE = /^[A-Za-z0-9._]+(?:\/[0-9]+)?$/;

  let callbackSeq = 0;

  // ==================== Pure Validators & Parsers ====================

  function shellQuote(str) {
    if (str === null || str === undefined) {
      throw new TypeError("shellQuote requires a non-null argument");
    }
    const text = String(str);
    if (text.includes("\0")) {
      throw new Error("NUL byte is not permitted in shell arguments");
    }
    return "'" + text.replace(/'/g, "'\\''") + "'";
  }

  function validatePackageName(pkg) {
    return (
      typeof pkg === "string" &&
      pkg.length > 0 &&
      pkg.length <= 255 &&
      !pkg.includes("..") &&
      PKG_ALLOWLIST_RE.test(pkg)
    );
  }

  function validateScopeTarget(target) {
    return (
      typeof target === "string" &&
      target.length > 0 &&
      target.length <= 265 &&
      !target.includes("..") &&
      SCOPE_TARGET_ALLOWLIST_RE.test(target)
    );
  }

  function parseModuleProp(text) {
    const result = {};
    if (typeof text !== "string" || text.length === 0) return result;
    const lines = text.replace(/\r\n/g, "\n").split("\n");
    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line || line.startsWith("#")) continue;
      const eqIdx = line.indexOf("=");
      if (eqIdx <= 0) continue;
      const key = line.slice(0, eqIdx).trim();
      const value = line.slice(eqIdx + 1).trim();
      if (key) {
        result[key] = value;
      }
    }
    return result;
  }

  function parseCliJson(raw) {
    if (typeof raw !== "string") {
      return { success: false, data: null, error: "Empty CLI response" };
    }
    const trimmed = raw.trim();
    if (!trimmed) {
      return { success: false, data: null, error: "Empty CLI response" };
    }

    let parsed = null;
    try {
      parsed = JSON.parse(trimmed);
    } catch (_) {
      const objStart = trimmed.indexOf("{");
      const objEnd = trimmed.lastIndexOf("}");
      const arrStart = trimmed.indexOf("[");
      const arrEnd = trimmed.lastIndexOf("]");
      let candidate = "";
      if (objStart !== -1 && objEnd > objStart && (arrStart === -1 || objStart < arrStart)) {
        candidate = trimmed.slice(objStart, objEnd + 1);
      } else if (arrStart !== -1 && arrEnd > arrStart) {
        candidate = trimmed.slice(arrStart, arrEnd + 1);
      }
      if (candidate) {
        try {
          parsed = JSON.parse(candidate);
        } catch (err) {
          return {
            success: false,
            data: null,
            error: err && err.message ? err.message : "Invalid CLI JSON output",
          };
        }
      }
    }

    if (parsed === null || typeof parsed !== "object") {
      return { success: false, data: null, error: "Invalid CLI JSON output" };
    }

    if (!Array.isArray(parsed) && Object.prototype.hasOwnProperty.call(parsed, "success")) {
      return {
        success: Boolean(parsed.success),
        data: parsed.data !== undefined ? parsed.data : null,
        error: parsed.error !== undefined && parsed.error !== null ? String(parsed.error) : null,
      };
    }

    return { success: true, data: parsed, error: null };
  }

  function filterModules(modules, query, filterMode) {
    if (!Array.isArray(modules)) return [];
    const normalizedQuery = typeof query === "string" ? query.trim().toLowerCase() : "";
    const mode = filterMode === "enabled" || filterMode === "disabled" ? filterMode : "all";

    return modules.filter((mod) => {
      if (!mod || typeof mod !== "object") return false;
      const pkg = String(mod.PACKAGE || mod.packageName || "");
      const statusStr = String(mod.STATUS || mod.status || "").toLowerCase();
      const isEnabled = mod.enabled === true || statusStr === "enabled";

      if (mode === "enabled" && !isEnabled) return false;
      if (mode === "disabled" && isEnabled) return false;
      if (normalizedQuery && !pkg.toLowerCase().includes(normalizedQuery)) return false;
      return true;
    });
  }

  function tailLines(text, maxLines) {
    if (typeof text !== "string" || text.length === 0) return "";
    if (maxLines === 0) return "";
    const limit = Number.isFinite(maxLines) && maxLines > 0 ? Math.floor(maxLines) : 500;
    const lines = text.replace(/\r\n/g, "\n").split("\n");
    if (lines.length > 1 && lines[lines.length - 1] === "") {
      lines.pop();
    }
    if (lines.length <= limit) return lines.join("\n");
    return lines.slice(-limit).join("\n");
  }

  function buildCliCommand(args) {
    const parts = ["/system/bin/sh", shellQuote(CLI_PATH)];
    for (const arg of args) {
      parts.push(shellQuote(String(arg)));
    }
    return parts.join(" ");
  }

  // ==================== Root Bridge & Shell Calls ====================

  function hasRootBridge() {
    return (
      typeof window !== "undefined" &&
      Boolean(window.ksu) &&
      typeof window.ksu.exec === "function"
    );
  }

  function execShell(cmd, options) {
    if (!hasRootBridge()) {
      return Promise.resolve({
        errno: -1,
        stdout: "",
        stderr: "Preview Mode: window.ksu.exec unavailable",
      });
    }

    const opts = options && typeof options === "object" ? options : {};
    const timeoutMs = Number.isFinite(opts.timeoutMs) && opts.timeoutMs > 0 ? opts.timeoutMs : 15000;
    const ksuOptions = opts.ksuOptions && typeof opts.ksuOptions === "object" ? opts.ksuOptions : {};

    return new Promise((resolve) => {
      const cbName = `__vector_ksu_cb_${++callbackSeq}_${Date.now()}`;
      let settled = false;
      let timerId = null;

      function cleanup() {
        if (timerId !== null) {
          clearTimeout(timerId);
          timerId = null;
        }
        try {
          delete window[cbName];
        } catch (_) {
          window[cbName] = undefined;
        }
      }

      window[cbName] = function (errno, stdout, stderr) {
        if (settled) return;
        settled = true;
        cleanup();
        resolve({
          errno: typeof errno === "number" ? errno : Number(errno) || 0,
          stdout: typeof stdout === "string" ? stdout : String(stdout || ""),
          stderr: typeof stderr === "string" ? stderr : String(stderr || ""),
        });
      };

      timerId = setTimeout(() => {
        if (settled) return;
        settled = true;
        cleanup();
        resolve({
          errno: -1,
          stdout: "",
          stderr: "Command timed out after " + timeoutMs + "ms",
        });
      }, timeoutMs);

      try {
        window.ksu.exec(cmd, JSON.stringify(ksuOptions), cbName);
      } catch (err) {
        if (!settled) {
          settled = true;
          cleanup();
          resolve({
            errno: -1,
            stdout: "",
            stderr: err && err.message ? err.message : "Failed to invoke ksu.exec",
          });
        }
      }
    });
  }

  async function execCliJson(args, options) {
    const res = await execShell(buildCliCommand(["--json", ...args]), options);
    const parsed = parseCliJson(res.stdout);
    if (!parsed.success && !parsed.error) {
      parsed.error = res.stderr.trim() || `CLI exited with status ${res.errno}`;
    }
    return {
      errno: res.errno,
      stderr: res.stderr,
      ...parsed,
    };
  }

  function buildSystemProbeCommand() {
    return [
      "printf 'android_release=%s\\n' \"$(getprop ro.build.version.release 2>/dev/null)\"",
      "printf 'android_sdk=%s\\n' \"$(getprop ro.build.version.sdk 2>/dev/null)\"",
      "printf 'kernel=%s\\n' \"$(uname -r 2>/dev/null)\"",
      "printf 'abi=%s\\n' \"$(getprop ro.product.cpu.abi 2>/dev/null)\"",
      "if [ -e " + shellQuote(ASSISTANT_PRIMARY_FLAG) + " ] || [ -e " + shellQuote(ASSISTANT_LEGACY_FLAG) + " ]; then printf 'assistant=1\\n'; else printf 'assistant=0\\n'; fi",
      "root_impl=\"Unknown\"",
      "if [ -d /data/adb/ksu ]; then root_impl=\"KernelSU\"; elif [ -d /data/adb/ap ]; then root_impl=\"APatch\"; elif [ -d /data/adb/magisk ] || command -v magisk >/dev/null 2>&1; then root_impl=\"Magisk\"; fi",
      "printf 'root_impl=%s\\n' \"$root_impl\"",
      "zygisk_impl=\"Unknown\"",
      "for zprop in /data/adb/modules/zygisksu/module.prop /data/adb/modules/rezygisk/module.prop /data/adb/modules/neozygisk/module.prop; do zdir=\"${zprop%/module.prop}\"; if [ -f \"$zprop\" ] && [ ! -e \"$zdir/disable\" ] && [ ! -e \"$zdir/remove\" ]; then zname=$(sed -n 's/^name=//p' \"$zprop\" 2>/dev/null | head -n 1); [ -n \"$zname\" ] && zygisk_impl=\"$zname\" && break; fi; done",
      "if [ \"$zygisk_impl\" = \"Unknown\" ] && [ \"$root_impl\" = \"Magisk\" ]; then zygisk_impl=\"Magisk Zygisk\"; fi",
      "printf 'zygisk_impl=%s\\n' \"$zygisk_impl\"",
      "daemon_pid=\"\"",
      "for p in /proc/[0-9]*; do [ -r \"$p/cmdline\" ] || continue; cmd=$(tr '\\000' ' ' < \"$p/cmdline\" 2>/dev/null); case \"$cmd\" in vectord*|*org.matrix.vector.daemon.VectorDaemon*) daemon_pid=\"${p#/proc/}\"; break;; esac; done",
      "printf 'daemon_pid=%s\\n' \"$daemon_pid\"",
      "shadow_state=\"Daemon Offline\"",
      "if [ -n \"$daemon_pid\" ] && [ -r \"/proc/$daemon_pid/mountinfo\" ]; then pid1_leak=0; if [ -r /proc/1/mountinfo ]; then pid1_leak=$(awk '$5 == \"/data/resource-cache\" && index($4, \".resource-cache\") > 0 { c++ } END { print c + 0 }' /proc/1/mountinfo 2>/dev/null); fi; daemon_shadow=$(awk '$5 == \"/data/resource-cache\" { c++ } END { print c + 0 }' \"/proc/$daemon_pid/mountinfo\" 2>/dev/null); if [ \"${pid1_leak:-0}\" -gt 0 ]; then shadow_state=\"Leaked (Global NS)\"; elif [ \"${daemon_shadow:-0}\" -gt 0 ]; then shadow_state=\"Isolated (Private NS)\"; else shadow_state=\"Unshadowed (Shared NS)\"; fi; elif [ -n \"$daemon_pid\" ]; then shadow_state=\"Active (NS unreadable)\"; fi",
      "printf 'shadow_state=%s\\n' \"$shadow_state\"",
    ].join("; ");
  }

  // ==================== UI Controller ====================

  function createAppController() {
    const state = {
      activeTab: "home",
      previewMode: !hasRootBridge(),
      refreshing: false,
      modules: [],
      modulesLoaded: false,
      moduleFilter: "all",
      moduleQuery: "",
      logSource: "framework",
      logQuery: "",
      rawLogText: "",
      logsLoaded: false,
      scopeModulePkg: "",
      scopeEntries: [],
      statusData: null,
      moduleProp: {},
      systemProbe: {},
      verboseLogEnabled: false,
      statusNotificationEnabled: false,
      assistantEnabled: false,
      toastTimer: null,
      confirmAction: null,
    };

    const el = {};

    function byId(id) {
      return document.getElementById(id);
    }

    function cacheElements() {
      el.refreshBtn = byId("btn-refresh");
      el.refreshIcon = byId("refresh-icon");
      el.heroBanner = byId("hero-banner");
      el.heroIconOk = byId("hero-icon-ok");
      el.heroIconWarn = byId("hero-icon-warn");
      el.heroIconErr = byId("hero-icon-err");
      el.heroTitle = byId("hero-status-title");
      el.heroSubtitle = byId("hero-subtitle");
      el.badgeApi = byId("badge-api");
      el.badgeZygisk = byId("badge-zygisk");
      el.badgeAssistant = byId("badge-assistant");
      el.badgeShadow = byId("badge-shadow");
      el.kpiModules = byId("kpi-modules-value");
      el.kpiApi = byId("kpi-api-value");
      el.kpiPid = byId("kpi-pid-value");
      el.kpiAssistant = byId("kpi-assistant-value");
      el.btnOpenManager = byId("btn-open-manager");
      el.btnSoftReboot = byId("btn-soft-reboot");
      el.envModuleBuild = byId("env-module-build");
      el.envAndroidSdk = byId("env-android-sdk");
      el.envKernel = byId("env-kernel");
      el.envAbi = byId("env-abi");
      el.envRootZygisk = byId("env-root-zygisk");
      el.envShadow = byId("env-shadow");

      el.modulesSearch = byId("modules-search");
      el.modulesListCard = byId("modules-list-card");

      el.logsSearch = byId("logs-search");
      el.btnLogRefresh = byId("btn-log-refresh");
      el.btnLogCopy = byId("btn-log-copy");
      el.btnLogClear = byId("btn-log-clear");
      el.logOutput = byId("log-output");

      el.switchAssistant = byId("switch-assistant");
      el.switchStatusNotification = byId("switch-status-notification");
      el.switchVerboseLog = byId("switch-verbose-log");
      el.btnDbBackup = byId("btn-db-backup");
      el.btnRestartDaemon = byId("btn-restart-daemon");

      el.confirmDialog = byId("confirm-dialog");
      el.confirmTitle = byId("confirm-dialog-title");
      el.confirmMessage = byId("confirm-dialog-message");
      el.confirmCancel = byId("confirm-dialog-cancel");
      el.confirmConfirm = byId("confirm-dialog-confirm");

      el.scopeDialog = byId("scope-dialog");
      el.scopeTitle = byId("scope-dialog-title");
      el.scopeClose = byId("scope-dialog-close");
      el.scopeDone = byId("scope-dialog-done");
      el.scopeForm = byId("scope-add-form");
      el.scopeInput = byId("scope-target-input");
      el.scopeAddBtn = byId("scope-add-btn");
      el.scopeError = byId("scope-error");
      el.scopeList = byId("scope-list");

      el.toast = byId("toast");
    }

    function showToast(message) {
      const text = String(message || "");
      if (!text) return;
      if (el.toast) {
        el.toast.textContent = text;
        el.toast.removeAttribute("hidden");
        if (state.toastTimer !== null) {
          clearTimeout(state.toastTimer);
        }
        state.toastTimer = setTimeout(() => {
          if (el.toast) {
            el.toast.setAttribute("hidden", "");
          }
          state.toastTimer = null;
        }, 3200);
        return;
      }
      if (typeof window !== "undefined" && window.ksu && typeof window.ksu.toast === "function") {
        window.ksu.toast(text);
      }
    }

    function openDialog(dialogEl) {
      if (!dialogEl) return;
      if (typeof dialogEl.showModal === "function") {
        if (!dialogEl.open) dialogEl.showModal();
      } else {
        dialogEl.setAttribute("open", "");
      }
    }

    function closeDialog(dialogEl) {
      if (!dialogEl) return;
      if (typeof dialogEl.close === "function") {
        if (dialogEl.open) dialogEl.close();
      } else {
        dialogEl.removeAttribute("open");
      }
    }

    function openConfirmDialog({ title, message, confirmLabel, dangerous, onConfirm }) {
      if (!el.confirmDialog) return;
      el.confirmTitle.textContent = title;
      el.confirmMessage.textContent = message;
      el.confirmConfirm.textContent = confirmLabel || "Confirm";
      el.confirmConfirm.className = dangerous ? "u-btn u-btn-danger" : "u-btn u-btn-primary";
      state.confirmAction = onConfirm;
      openDialog(el.confirmDialog);
    }

    function setHeroVisualState(variant) {
      el.heroBanner.classList.remove("is-error", "is-warning");
      el.heroIconOk.setAttribute("hidden", "");
      el.heroIconWarn.setAttribute("hidden", "");
      el.heroIconErr.setAttribute("hidden", "");

      if (variant === "error") {
        el.heroBanner.classList.add("is-error");
        el.heroIconErr.removeAttribute("hidden");
      } else if (variant === "warning") {
        el.heroBanner.classList.add("is-warning");
        el.heroIconWarn.removeAttribute("hidden");
      } else {
        el.heroIconOk.removeAttribute("hidden");
      }
    }

    function renderHome() {
      const prop = state.moduleProp;
      const probe = state.systemProbe;
      const status = state.statusData;

      const modVersion = prop.version || "--";
      const daemonPid = probe.daemon_pid || "";
      const androidVer = probe.android_release || "--";
      const sdkVer = probe.android_sdk || "--";
      const kernelVer = probe.kernel || "--";
      const abi = probe.abi || "--";
      const rootImpl = probe.root_impl || "--";
      const zygiskImpl = probe.zygisk_impl || "--";
      const shadowState = probe.shadow_state || "--";

      if (state.previewMode) {
        setHeroVisualState("warning");
        el.heroTitle.textContent = "Preview Mode (No Root Bridge)";
        el.heroSubtitle.textContent =
          "Module zygisk_vector • Browser preview without KernelSU / APatch root bridge";

        el.badgeApi.textContent = "API --";
        el.badgeApi.className = "u-badge";
        el.badgeZygisk.textContent = "Bridge Off";
        el.badgeZygisk.className = "u-badge is-alert";
        el.badgeAssistant.textContent = "Assistant --";
        el.badgeAssistant.className = "u-badge";
        el.badgeShadow.textContent = "Shadow --";
        el.badgeShadow.className = "u-badge";

        el.kpiModules.textContent = "--";
        el.kpiApi.textContent = "--";
        el.kpiPid.textContent = "--";
        el.kpiAssistant.textContent = "Off";

        el.envModuleBuild.textContent = "Browser Preview (zygisk_vector)";
        el.envAndroidSdk.textContent = "Unavailable in browser preview";
        el.envKernel.textContent = "Unavailable in browser preview";
        el.envAbi.textContent = "Unavailable in browser preview";
        el.envRootZygisk.textContent = "No window.ksu.exec bridge";
        el.envShadow.textContent = "No root probe available";
        return;
      }

      const apiVer = status && status["API Version"] !== undefined ? String(status["API Version"]) : "--";
      const fwVer = status && status["Framework Version"] ? String(status["Framework Version"]) : "";
      const verCode = status && status["Version Code"] !== undefined ? String(status["Version Code"]) : "";
      const enabledCount =
        status && status["Enabled Modules"] !== undefined
          ? String(status["Enabled Modules"])
          : state.modulesLoaded
            ? String(filterModules(state.modules, "", "enabled").length)
            : "--";

      const isHealthy = Boolean(status);
      const shadowLeaked = shadowState === "Leaked (Global NS)";

      if (!isHealthy) {
        setHeroVisualState("error");
        el.heroTitle.textContent = daemonPid ? "Daemon Unresponsive" : "Vector Daemon Offline";
        el.heroSubtitle.textContent = `Module zygisk_vector • ${modVersion}`;
      } else if (shadowLeaked) {
        setHeroVisualState("warning");
        el.heroTitle.textContent = "Active (Shadow Leak Warning)";
        el.heroSubtitle.textContent = `v${fwVer || "--"} (code ${verCode || "--"}) • ${modVersion}`;
      } else {
        setHeroVisualState("ok");
        el.heroTitle.textContent = "Vector-SRX Active";
        el.heroSubtitle.textContent = `v${fwVer || "--"} (code ${verCode || "--"}) • ${modVersion}`;
      }

      el.badgeApi.textContent = `API ${apiVer}`;
      el.badgeApi.className = isHealthy ? "u-badge is-success" : "u-badge is-alert";

      el.badgeZygisk.textContent = zygiskImpl !== "--" ? zygiskImpl : "Zygisk --";
      el.badgeZygisk.className = "u-badge";

      el.badgeAssistant.textContent = state.assistantEnabled ? "Assistant On" : "Assistant Off";
      el.badgeAssistant.className = state.assistantEnabled ? "u-badge is-success" : "u-badge";

      el.badgeShadow.textContent = `Shadow: ${shadowState}`;
      el.badgeShadow.className = shadowLeaked ? "u-badge is-alert" : "u-badge";

      el.kpiModules.textContent = enabledCount;
      el.kpiApi.textContent = apiVer;
      el.kpiPid.textContent = daemonPid || "--";
      el.kpiAssistant.textContent = state.assistantEnabled ? "On" : "Off";

      el.envModuleBuild.textContent =
        modVersion !== "--"
          ? `${prop.name || "Vector-SRX"} ${modVersion}`
          : fwVer
            ? `Vector-SRX v${fwVer} (${verCode || "--"})`
            : "--";
      el.envAndroidSdk.textContent =
        androidVer !== "--" || sdkVer !== "--" ? `Android ${androidVer} (API ${sdkVer})` : "--";
      el.envKernel.textContent = kernelVer;
      el.envAbi.textContent = abi;
      el.envRootZygisk.textContent = `${rootImpl} / ${zygiskImpl}`;
      el.envShadow.textContent = shadowState;
    }

    function renderSettingsSwitches() {
      el.switchAssistant.setAttribute("aria-checked", state.assistantEnabled ? "true" : "false");
      el.switchStatusNotification.setAttribute(
        "aria-checked",
        state.statusNotificationEnabled ? "true" : "false"
      );
      el.switchVerboseLog.setAttribute("aria-checked", state.verboseLogEnabled ? "true" : "false");
    }

    function createEmptyRow(text) {
      const box = document.createElement("div");
      box.className = "u-empty-state";
      box.textContent = text;
      return box;
    }

    function renderModules() {
      if (!el.modulesListCard) return;

      if (state.previewMode) {
        el.modulesListCard.replaceChildren(
          createEmptyRow(
            "Preview Mode: Module listing and toggles require KernelSU / APatch root execution (window.ksu.exec)."
          )
        );
        return;
      }

      if (!state.modulesLoaded) {
        el.modulesListCard.replaceChildren(createEmptyRow("Loading installed modules…"));
        return;
      }

      const filtered = filterModules(state.modules, state.moduleQuery, state.moduleFilter);
      if (filtered.length === 0) {
        const msg =
          state.modules.length === 0
            ? "No Xposed modules detected on this device."
            : "No modules match your current search or filter.";
        el.modulesListCard.replaceChildren(createEmptyRow(msg));
        return;
      }

      const fragment = document.createDocumentFragment();
      for (const mod of filtered) {
        const pkg = String(mod.PACKAGE || "");
        const uidText = mod.UID !== undefined && mod.UID !== null ? `UID ${mod.UID}` : "UID --";
        const isEnabled = String(mod.STATUS || "").toLowerCase() === "enabled";

        const row = document.createElement("div");
        row.className = "u-settings-row";

        const body = document.createElement("div");
        body.className = "u-settings-body";

        const title = document.createElement("div");
        title.className = "u-settings-title";
        title.textContent = pkg;

        const desc = document.createElement("div");
        desc.className = "u-settings-desc";
        desc.textContent = `${uidText} • ${isEnabled ? "Enabled" : "Disabled"}`;

        body.appendChild(title);
        body.appendChild(desc);

        const controls = document.createElement("div");
        controls.className = "u-row-controls";

        const scopeBtn = document.createElement("button");
        scopeBtn.type = "button";
        scopeBtn.className = "u-btn u-btn-outlined";
        scopeBtn.textContent = "Scope";
        scopeBtn.setAttribute("aria-label", `Manage scope for ${pkg}`);
        scopeBtn.addEventListener("click", () => openScopeDialog(pkg));

        const toggleBtn = document.createElement("button");
        toggleBtn.type = "button";
        toggleBtn.className = "u-switch";
        toggleBtn.setAttribute("role", "switch");
        toggleBtn.setAttribute("aria-checked", isEnabled ? "true" : "false");
        toggleBtn.setAttribute("aria-label", `Toggle ${pkg}`);
        toggleBtn.addEventListener("click", () => toggleModule(pkg, !isEnabled, toggleBtn));

        controls.appendChild(scopeBtn);
        controls.appendChild(toggleBtn);

        row.appendChild(body);
        row.appendChild(controls);
        fragment.appendChild(row);
      }

      el.modulesListCard.replaceChildren(fragment);
    }

    function renderLogs() {
      if (!el.logOutput) return;

      if (state.previewMode) {
        const previewLines = [
          "Preview Mode (No Root Bridge): window.ksu.exec is unavailable.",
          `Source selected: ${state.logSource}`,
          "Open this WebUI inside KernelSU, KernelSU Next, APatch, or WebUI-X to stream live framework, verbose, and boot logs.",
        ].join("\n");
        el.logOutput.textContent = applyLogFilter(previewLines, state.logQuery);
        return;
      }

      if (!state.logsLoaded) {
        el.logOutput.textContent = "Loading logs…";
        return;
      }

      const filtered = applyLogFilter(state.rawLogText, state.logQuery);
      el.logOutput.textContent = filtered || "(Log output is empty)";
    }

    function applyLogFilter(text, query) {
      if (!text) return "";
      const q = typeof query === "string" ? query.trim().toLowerCase() : "";
      if (!q) return text;
      const matched = text
        .split("\n")
        .filter((line) => line.toLowerCase().includes(q));
      return matched.join("\n");
    }

    function renderScopeList() {
      if (!el.scopeList) return;
      if (!state.scopeEntries || state.scopeEntries.length === 0) {
        el.scopeList.replaceChildren(
          createEmptyRow("No target applications in this module's scope.")
        );
        return;
      }

      const fragment = document.createDocumentFragment();
      for (const entry of state.scopeEntries) {
        const appPkg = String(entry.APP_PACKAGE || "");
        const userId = entry.USER_ID !== undefined && entry.USER_ID !== null ? Number(entry.USER_ID) : 0;

        const row = document.createElement("div");
        row.className = "u-scope-row";

        const info = document.createElement("div");
        const pkgEl = document.createElement("div");
        pkgEl.className = "u-scope-pkg";
        pkgEl.textContent = appPkg;

        const userEl = document.createElement("div");
        userEl.className = "u-scope-user";
        userEl.textContent = `User ${Number.isFinite(userId) ? userId : 0}`;

        info.appendChild(pkgEl);
        info.appendChild(userEl);

        const rmBtn = document.createElement("button");
        rmBtn.type = "button";
        rmBtn.className = "u-btn u-btn-danger-outlined";
        rmBtn.textContent = "Remove";
        rmBtn.setAttribute("aria-label", `Remove ${appPkg} user ${userId} from scope`);
        rmBtn.addEventListener("click", () => removeScopeEntry(appPkg, userId, rmBtn));

        row.appendChild(info);
        row.appendChild(rmBtn);
        fragment.appendChild(row);
      }

      el.scopeList.replaceChildren(fragment);
    }

    // ==================== Data Loaders & Mutations ====================

    async function refreshStatusAndTelemetry() {
      state.previewMode = !hasRootBridge();
      if (state.previewMode) {
        renderHome();
        renderSettingsSwitches();
        return;
      }

      const [propRes, probeRes, statusRes, verboseRes] = await Promise.all([
        execShell(`cat ${shellQuote(MODULE_PROP_PATH)} 2>/dev/null`),
        execShell(buildSystemProbeCommand()),
        execCliJson(["status"]),
        execCliJson(["config", "get", "verbose-log"]),
      ]);

      state.moduleProp = parseModuleProp(propRes.stdout);
      state.systemProbe = parseModuleProp(probeRes.stdout);
      state.assistantEnabled = state.systemProbe.assistant === "1";

      if (statusRes.success && statusRes.data && typeof statusRes.data === "object") {
        state.statusData = statusRes.data;
        if (statusRes.data["Status Notification"] !== undefined) {
          state.statusNotificationEnabled = Boolean(statusRes.data["Status Notification"]);
        }
      } else {
        state.statusData = null;
      }

      if (verboseRes.success && verboseRes.data && typeof verboseRes.data === "object") {
        state.verboseLogEnabled = Boolean(verboseRes.data.VALUE);
      }

      renderHome();
      renderSettingsSwitches();
    }

    async function loadModules() {
      state.previewMode = !hasRootBridge();
      if (state.previewMode) {
        renderModules();
        return;
      }

      const res = await execCliJson(["modules", "ls"]);
      state.modulesLoaded = true;
      if (res.success && Array.isArray(res.data)) {
        state.modules = res.data;
      } else {
        state.modules = [];
        if (res.error) showToast(`Modules: ${res.error}`);
      }
      renderModules();
      renderHome();
    }

    async function toggleModule(pkg, enable, switchEl) {
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }
      if (!validatePackageName(pkg)) {
        showToast("Invalid package name");
        return;
      }

      const action = enable ? "enable" : "disable";
      if (switchEl) switchEl.disabled = true;

      const res = await execCliJson(["modules", action, pkg]);
      if (switchEl) switchEl.disabled = false;

      const failed =
        res.data && Array.isArray(res.data.Failed) ? res.data.Failed : [];

      if (res.success && !failed.includes(pkg)) {
        const target = state.modules.find((m) => m && m.PACKAGE === pkg);
        if (target) {
          target.STATUS = enable ? "enabled" : "disabled";
        }
        renderModules();
        refreshStatusAndTelemetry();
        showToast(`${pkg} ${enable ? "enabled" : "disabled"}`);
      } else {
        if (switchEl) {
          switchEl.setAttribute("aria-checked", enable ? "false" : "true");
        }
        showToast(res.error || `Failed to ${action} ${pkg}`);
      }
    }

    async function loadLogs() {
      state.previewMode = !hasRootBridge();
      if (state.previewMode) {
        renderLogs();
        return;
      }

      state.logsLoaded = false;
      renderLogs();

      let cmd;
      if (state.logSource === "verbose") {
        cmd = buildCliCommand(["log", "cat", "-v"]);
      } else if (state.logSource === "boot") {
        cmd = `[ -r ${shellQuote(BOOT_LOG_PATH)} ] && cat ${shellQuote(BOOT_LOG_PATH)} || printf '%s\\n' '[daemon_boot.log not found]'`;
      } else {
        cmd = buildCliCommand(["log", "cat"]);
      }

      const res = await execShell(cmd, { timeoutMs: 15000 });
      state.logsLoaded = true;
      const body = res.stdout.trim() ? res.stdout : res.stderr;
      state.rawLogText = tailLines(body, 500);
      renderLogs();
    }

    async function clearActiveLogs() {
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }

      if (state.logSource === "boot") {
        const res = await execShell(`: > ${shellQuote(BOOT_LOG_PATH)}`);
        if (res.errno === 0) {
          showToast("Boot log cleared");
          await loadLogs();
        } else {
          showToast(res.stderr.trim() || "Failed to clear boot log");
        }
        return;
      }

      const args = state.logSource === "verbose" ? ["log", "clear", "-v"] : ["log", "clear"];
      const res = await execCliJson(args);
      if (res.success) {
        showToast("Logs cleared");
        await loadLogs();
      } else {
        showToast(res.error || "Failed to clear logs");
      }
    }

    async function copyLogs() {
      const text = el.logOutput ? el.logOutput.textContent || "" : "";
      if (!text) {
        showToast("No log text to copy");
        return;
      }

      try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          await navigator.clipboard.writeText(text);
          showToast("Logs copied to clipboard");
          return;
        }
      } catch (_) {}

      try {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        const copied = typeof document.execCommand === "function" && document.execCommand("copy");
        document.body.removeChild(area);
        showToast(copied ? "Logs copied to clipboard" : "Clipboard copy unavailable");
      } catch (_) {
        showToast("Clipboard copy unavailable");
      }
    }

    async function openScopeDialog(pkg) {
      if (!validatePackageName(pkg)) {
        showToast("Invalid module package name");
        return;
      }

      state.scopeModulePkg = pkg;
      state.scopeEntries = [];
      el.scopeTitle.textContent = `Scope • ${pkg}`;
      el.scopeInput.value = "";
      el.scopeError.setAttribute("hidden", "");
      el.scopeError.textContent = "";
      el.scopeList.replaceChildren(createEmptyRow("Loading module scope…"));
      openDialog(el.scopeDialog);

      if (state.previewMode) {
        el.scopeList.replaceChildren(
          createEmptyRow("Preview Mode: Scope inspection requires KernelSU / APatch root bridge.")
        );
        return;
      }

      await refreshScopeList();
    }

    async function refreshScopeList() {
      const pkg = state.scopeModulePkg;
      if (!validatePackageName(pkg)) return;

      const res = await execCliJson(["scope", "ls", pkg]);
      if (res.success && Array.isArray(res.data)) {
        state.scopeEntries = res.data;
        el.scopeError.setAttribute("hidden", "");
        renderScopeList();
      } else {
        state.scopeEntries = [];
        renderScopeList();
        el.scopeError.textContent = res.error || "Failed to load module scope";
        el.scopeError.removeAttribute("hidden");
      }
    }

    async function addScopeEntry(rawTarget) {
      const target = String(rawTarget || "").trim();
      if (!validateScopeTarget(target)) {
        el.scopeError.textContent =
          "Invalid target. Use package.name or package.name/userId (letters, digits, '.', '_').";
        el.scopeError.removeAttribute("hidden");
        return;
      }
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }
      if (!validatePackageName(state.scopeModulePkg)) return;

      el.scopeAddBtn.disabled = true;
      el.scopeError.setAttribute("hidden", "");
      const res = await execCliJson(["scope", "add", state.scopeModulePkg, target]);
      el.scopeAddBtn.disabled = false;

      if (res.success) {
        el.scopeInput.value = "";
        showToast(`Added ${target} to scope`);
        await refreshScopeList();
      } else {
        el.scopeError.textContent = res.error || "Failed to add scope target";
        el.scopeError.removeAttribute("hidden");
      }
    }

    async function removeScopeEntry(appPkg, userId, btnEl) {
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }
      const uid = Number.isFinite(userId) ? Math.max(0, Math.floor(userId)) : 0;
      const target = `${appPkg}/${uid}`;
      if (!validatePackageName(state.scopeModulePkg) || !validateScopeTarget(target)) {
        showToast("Invalid scope target");
        return;
      }

      if (btnEl) btnEl.disabled = true;
      const res = await execCliJson(["scope", "rm", state.scopeModulePkg, target]);
      if (btnEl) btnEl.disabled = false;

      if (res.success) {
        showToast(`Removed ${appPkg} from scope`);
        await refreshScopeList();
      } else {
        el.scopeError.textContent = res.error || "Failed to remove scope target";
        el.scopeError.removeAttribute("hidden");
      }
    }

    async function toggleAssistantFlag() {
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }

      const next = !state.assistantEnabled;
      el.switchAssistant.disabled = true;
      const cmd = next
        ? `mkdir -p ${shellQuote(VECTOR_DATA_DIR)} && : > ${shellQuote(ASSISTANT_PRIMARY_FLAG)}`
        : `rm -f ${shellQuote(ASSISTANT_PRIMARY_FLAG)} ${shellQuote(ASSISTANT_LEGACY_FLAG)}`;

      const res = await execShell(cmd);
      el.switchAssistant.disabled = false;

      if (res.errno === 0) {
        state.assistantEnabled = next;
        renderSettingsSwitches();
        renderHome();
        showToast(
          next
            ? "Zygisk-Assistant enabled (active on next app launch)"
            : "Zygisk-Assistant disabled"
        );
      } else {
        renderSettingsSwitches();
        showToast(res.stderr.trim() || "Failed to update Zygisk-Assistant flag");
      }
    }

    async function toggleCliConfig(key, currentVal, switchEl, label) {
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }
      if (key !== "status-notification" && key !== "verbose-log") return;

      const next = !currentVal;
      if (switchEl) switchEl.disabled = true;
      const res = await execCliJson(["config", "set", key, next ? "true" : "false"]);
      if (switchEl) switchEl.disabled = false;

      if (res.success) {
        if (key === "status-notification") state.statusNotificationEnabled = next;
        if (key === "verbose-log") state.verboseLogEnabled = next;
        renderSettingsSwitches();
        showToast(`${label} ${next ? "enabled" : "disabled"}`);
      } else {
        renderSettingsSwitches();
        showToast(res.error || `Failed to update ${label}`);
      }
    }

    async function backupDatabase() {
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }

      el.btnDbBackup.disabled = true;
      const cmd = `mkdir -p ${shellQuote(VECTOR_DATA_DIR)} && ${buildCliCommand([
        "--json",
        "db",
        "backup",
        BACKUP_DB_PATH,
      ])}`;
      const res = await execShell(cmd);
      el.btnDbBackup.disabled = false;

      const parsed = parseCliJson(res.stdout);
      if (parsed.success) {
        showToast(`Database backed up to ${BACKUP_DB_PATH}`);
      } else {
        showToast(parsed.error || res.stderr.trim() || "Database backup failed");
      }
    }

    async function launchVectorManager() {
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }

      const res = await execShell(`/system/bin/sh ${shellQuote(ACTION_SH_PATH)}`);
      if (res.errno === 0 && !/error:/i.test(res.stderr)) {
        showToast("Launched Vector-SRX Manager");
      } else {
        showToast(res.stderr.trim() || res.stdout.trim() || "Failed to launch Vector Manager");
      }
    }

    async function executeSoftRebootRecovery() {
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }

      showToast("Cleaning mounts and restarting Vector daemon…");
      const cmd = `/system/bin/sh ${shellQuote(SOFT_REBOOT_SH_PATH)} --force && /system/bin/sh ${shellQuote(SERVICE_SH_PATH)}`;
      const res = await execShell(cmd, { timeoutMs: 25000 });

      if (res.errno === 0) {
        showToast("Daemon restart initiated; refreshing status");
        await refreshAll();
      } else {
        showToast(res.stderr.trim() || "Daemon restart returned an error");
      }
    }

    async function refreshAll() {
      if (state.refreshing) return;
      state.refreshing = true;
      if (el.refreshIcon) el.refreshIcon.classList.add("is-spinning");

      try {
        await refreshStatusAndTelemetry();
        if (state.activeTab === "modules" || state.modulesLoaded) {
          await loadModules();
        }
        if (state.activeTab === "logs" || state.logsLoaded) {
          await loadLogs();
        }
      } finally {
        state.refreshing = false;
        if (el.refreshIcon) el.refreshIcon.classList.remove("is-spinning");
      }
    }

    function switchTab(tabName) {
      if (!tabName) return;
      state.activeTab = tabName;

      document.querySelectorAll("[data-tab-panel]").forEach((panel) => {
        if (panel.getAttribute("data-tab-panel") === tabName) {
          panel.removeAttribute("hidden");
        } else {
          panel.setAttribute("hidden", "");
        }
      });

      document.querySelectorAll("[data-nav-tab]").forEach((btn) => {
        if (btn.getAttribute("data-nav-tab") === tabName) {
          btn.setAttribute("aria-current", "page");
        } else {
          btn.removeAttribute("aria-current");
        }
      });

      if (tabName === "modules" && !state.modulesLoaded) {
        loadModules();
      } else if (tabName === "logs" && !state.logsLoaded) {
        loadLogs();
      }
    }

    function bindEvents() {
      document.querySelectorAll("[data-nav-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const tab = btn.getAttribute("data-nav-tab");
          if (tab) switchTab(tab);
        });
      });

      if (el.refreshBtn) {
        el.refreshBtn.addEventListener("click", () => refreshAll());
      }

      if (el.btnOpenManager) {
        el.btnOpenManager.addEventListener("click", () => launchVectorManager());
      }

      const triggerSoftRebootConfirm = () => {
        openConfirmDialog({
          title: "Restart Vector Daemon?",
          message:
            "This runs emulated-soft-reboot cleanup (--force), detaches stale dex2oat mounts, and relaunches vectord via service.sh.",
          confirmLabel: "Restart Daemon",
          dangerous: true,
          onConfirm: executeSoftRebootRecovery,
        });
      };

      if (el.btnSoftReboot) {
        el.btnSoftReboot.addEventListener("click", triggerSoftRebootConfirm);
      }
      if (el.btnRestartDaemon) {
        el.btnRestartDaemon.addEventListener("click", triggerSoftRebootConfirm);
      }

      if (el.modulesSearch) {
        el.modulesSearch.addEventListener("input", () => {
          state.moduleQuery = el.modulesSearch.value;
          renderModules();
        });
      }

      document.querySelectorAll("[data-module-filter]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const mode = btn.getAttribute("data-module-filter") || "all";
          state.moduleFilter = mode;
          document.querySelectorAll("[data-module-filter]").forEach((other) => {
            other.setAttribute(
              "aria-pressed",
              other.getAttribute("data-module-filter") === mode ? "true" : "false"
            );
          });
          renderModules();
        });
      });

      document.querySelectorAll("[data-log-source]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const source = btn.getAttribute("data-log-source") || "framework";
          state.logSource = source;
          document.querySelectorAll("[data-log-source]").forEach((other) => {
            other.setAttribute(
              "aria-pressed",
              other.getAttribute("data-log-source") === source ? "true" : "false"
            );
          });
          loadLogs();
        });
      });

      if (el.logsSearch) {
        el.logsSearch.addEventListener("input", () => {
          state.logQuery = el.logsSearch.value;
          renderLogs();
        });
      }

      if (el.btnLogRefresh) {
        el.btnLogRefresh.addEventListener("click", () => loadLogs());
      }
      if (el.btnLogCopy) {
        el.btnLogCopy.addEventListener("click", () => copyLogs());
      }
      if (el.btnLogClear) {
        el.btnLogClear.addEventListener("click", () => {
          openConfirmDialog({
            title: "Clear Log Buffer?",
            message: `Clear the currently selected ${state.logSource} log buffer?`,
            confirmLabel: "Clear Logs",
            dangerous: true,
            onConfirm: clearActiveLogs,
          });
        });
      }

      if (el.switchAssistant) {
        el.switchAssistant.addEventListener("click", () => toggleAssistantFlag());
      }
      if (el.switchStatusNotification) {
        el.switchStatusNotification.addEventListener("click", () =>
          toggleCliConfig(
            "status-notification",
            state.statusNotificationEnabled,
            el.switchStatusNotification,
            "Status Notification"
          )
        );
      }
      if (el.switchVerboseLog) {
        el.switchVerboseLog.addEventListener("click", () =>
          toggleCliConfig(
            "verbose-log",
            state.verboseLogEnabled,
            el.switchVerboseLog,
            "Verbose Daemon Logging"
          )
        );
      }
      if (el.btnDbBackup) {
        el.btnDbBackup.addEventListener("click", () => backupDatabase());
      }

      if (el.confirmCancel) {
        el.confirmCancel.addEventListener("click", () => closeDialog(el.confirmDialog));
      }
      if (el.confirmConfirm) {
        el.confirmConfirm.addEventListener("click", () => {
          const fn = state.confirmAction;
          state.confirmAction = null;
          closeDialog(el.confirmDialog);
          if (typeof fn === "function") fn();
        });
      }
      if (el.confirmDialog) {
        el.confirmDialog.addEventListener("click", (e) => {
          if (e.target === el.confirmDialog) closeDialog(el.confirmDialog);
        });
      }

      if (el.scopeClose) {
        el.scopeClose.addEventListener("click", () => closeDialog(el.scopeDialog));
      }
      if (el.scopeDone) {
        el.scopeDone.addEventListener("click", () => closeDialog(el.scopeDialog));
      }
      if (el.scopeDialog) {
        el.scopeDialog.addEventListener("click", (e) => {
          if (e.target === el.scopeDialog) closeDialog(el.scopeDialog);
        });
      }
      if (el.scopeForm) {
        el.scopeForm.addEventListener("submit", (e) => {
          e.preventDefault();
          addScopeEntry(el.scopeInput ? el.scopeInput.value : "");
        });
      }
    }

    function init() {
      cacheElements();
      bindEvents();
      refreshAll();
    }

    return {
      init,
      switchTab,
      refreshAll,
      loadModules,
      loadLogs,
    };
  }

  const api = {
    MODULE_DIR,
    CLI_PATH,
    BOOT_LOG_PATH,
    ASSISTANT_PRIMARY_FLAG,
    ASSISTANT_LEGACY_FLAG,
    BACKUP_DB_PATH,
    shellQuote,
    validatePackageName,
    validateScopeTarget,
    parseModuleProp,
    parseCliJson,
    filterModules,
    tailLines,
    buildCliCommand,
    hasRootBridge,
    execShell,
    execCliJson,
  };

  if (typeof document !== "undefined" && document && typeof document.addEventListener === "function") {
    const appController = createAppController();
    api.controller = appController;
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => appController.init());
    } else {
      appController.init();
    }
  }

  if (typeof window !== "undefined" && window) {
    window.VectorWebUI = api;
  } else if (global) {
    global.VectorWebUI = api;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
