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

  const PINNED_SCOPE_TARGETS = [
    {
      packageName: "system",
      label: "System Framework",
      isSystem: true,
      uid: 1000,
      pinned: true,
    },
    {
      packageName: "com.android.systemui",
      label: "System UI",
      isSystem: true,
      uid: null,
      pinned: true,
    },
  ];

  const PREVIEW_INSTALLED_APPS = [
    {
      packageName: "system",
      label: "System Framework",
      isSystem: true,
      uid: 1000,
      pinned: true,
    },
    {
      packageName: "com.android.systemui",
      label: "System UI",
      isSystem: true,
      uid: 10050,
      pinned: true,
    },
    {
      packageName: "com.android.settings",
      label: "Settings",
      isSystem: true,
      uid: 1000,
      pinned: false,
    },
    {
      packageName: "com.google.android.gms",
      label: "Google Play services",
      isSystem: true,
      uid: 10120,
      pinned: false,
    },
    {
      packageName: "com.google.android.youtube",
      label: "YouTube",
      isSystem: false,
      uid: 10201,
      pinned: false,
    },
    {
      packageName: "com.whatsapp",
      label: "WhatsApp",
      isSystem: false,
      uid: 10202,
      pinned: false,
    },
    {
      packageName: "org.matrix.vector.manager",
      label: "Vector-SRX Manager",
      isSystem: false,
      uid: 10203,
      pinned: false,
    },
  ];

  function normalizeScopePackage(pkg) {
    if (typeof pkg !== "string") return "";
    const trimmed = pkg.trim();
    if (!trimmed) return "";
    return trimmed === "android" ? "system" : trimmed;
  }

  function formatPackageFallbackLabel(pkg) {
    if (typeof pkg !== "string") return "";
    const base = pkg.split("/")[0].trim();
    if (!base) return "";
    if (base === "system" || base === "android") return "System Framework";
    if (base === "com.android.systemui") return "System UI";

    const segments = base.split(".").filter(Boolean);
    if (segments.length === 0) return "";
    let chosen = segments[segments.length - 1];
    if (chosen.toLowerCase() === "android" && segments.length >= 3) {
      chosen = segments[segments.length - 2];
    }

    const words = chosen
      .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
      .replace(/([A-Z]+)([A-Z][a-z])/g, "$1 $2")
      .replace(/[_-]+/g, " ")
      .trim()
      .split(/\s+/)
      .filter(Boolean);

    if (words.length === 0) return base;
    return words.map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
  }

  function lookupLabelInMap(pkg, appLabelMap) {
    if (!appLabelMap) return "";
    const norm = normalizeScopePackage(pkg);
    if (typeof appLabelMap.get === "function") {
      return appLabelMap.get(pkg) || (norm ? appLabelMap.get(norm) : "") || "";
    }
    if (typeof appLabelMap === "object") {
      if (Object.prototype.hasOwnProperty.call(appLabelMap, pkg) && appLabelMap[pkg]) {
        return String(appLabelMap[pkg]);
      }
      if (norm && Object.prototype.hasOwnProperty.call(appLabelMap, norm) && appLabelMap[norm]) {
        return String(appLabelMap[norm]);
      }
    }
    return "";
  }

  function resolveAppLabel(pkg, appLabelMap, explicitLabel) {
    if (typeof explicitLabel === "string" && explicitLabel.trim()) {
      return explicitLabel.trim();
    }
    if (typeof pkg !== "string" || !pkg.trim()) return "";
    const mapped = lookupLabelInMap(pkg, appLabelMap);
    if (mapped) return mapped;
    return formatPackageFallbackLabel(pkg) || pkg;
  }

  function filterModules(modules, query, filterMode, appLabelMap) {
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
      if (normalizedQuery) {
        const resolvedLabel = resolveAppLabel(
          pkg,
          appLabelMap,
          mod.LABEL || mod.appLabel || mod.label
        );
        const matchesPkg = pkg.toLowerCase().includes(normalizedQuery);
        const matchesLabel = resolvedLabel.toLowerCase().includes(normalizedQuery);
        if (!matchesPkg && !matchesLabel) return false;
      }
      return true;
    });
  }

  function parseBridgeJsonValue(val) {
    if (Array.isArray(val)) return val;
    if (typeof val !== "string") return null;
    const trimmed = val.trim();
    if (!trimmed) return null;
    try {
      return JSON.parse(trimmed);
    } catch (_) {
      return null;
    }
  }

  function parsePmPackageList(stdout) {
    if (typeof stdout !== "string" || !stdout.trim()) return [];
    const lines = stdout.replace(/\r\n/g, "\n").split("\n");
    let inSystem = false;
    const byPkg = new Map();

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) continue;
      if (line === "---SYS---") {
        inSystem = true;
        continue;
      }
      if (!line.startsWith("package:")) continue;
      const rawPkg = line.slice("package:".length).trim();
      const normPkg = normalizeScopePackage(rawPkg);
      if (!validatePackageName(normPkg)) continue;

      const existing = byPkg.get(normPkg);
      if (!existing) {
        byPkg.set(normPkg, {
          packageName: normPkg,
          label: formatPackageFallbackLabel(normPkg),
          isSystem: inSystem || normPkg === "system" || normPkg === "com.android.systemui",
          uid: null,
        });
      } else if (!inSystem) {
        existing.isSystem = false;
      }
    }

    return Array.from(byPkg.values());
  }

  function ensurePinnedInstalledApps(entries) {
    const byPkg = new Map();

    if (Array.isArray(entries)) {
      for (const item of entries) {
        if (!item || typeof item !== "object") continue;
        const rawPkg = String(item.packageName || item.pkg || "").trim();
        const normPkg = normalizeScopePackage(rawPkg);
        if (!validatePackageName(normPkg)) continue;

        const uidVal = item.uid !== undefined && item.uid !== null && Number.isFinite(Number(item.uid))
          ? Number(item.uid)
          : null;
        const rawLabel = String(item.label || item.appLabel || "").trim();
        const prev = byPkg.get(normPkg);

        byPkg.set(normPkg, {
          packageName: normPkg,
          label: rawLabel || (prev ? prev.label : formatPackageFallbackLabel(normPkg)),
          isSystem:
            typeof item.isSystem === "boolean"
              ? item.isSystem
              : prev
                ? prev.isSystem
                : normPkg === "system" || normPkg === "com.android.systemui",
          uid: uidVal !== null ? uidVal : prev ? prev.uid : null,
          pinned: Boolean(item.pinned) || (prev ? prev.pinned : false),
        });
      }
    }

    for (const pinned of PINNED_SCOPE_TARGETS) {
      const existing = byPkg.get(pinned.packageName);
      byPkg.set(pinned.packageName, {
        packageName: pinned.packageName,
        label: pinned.label,
        isSystem: true,
        uid: existing && existing.uid !== null ? existing.uid : pinned.uid,
        pinned: true,
      });
    }

    return Array.from(byPkg.values());
  }

  function parseScopeEntryItem(entry) {
    if (!entry) return null;
    let rawPkg = "";
    let rawUid;

    if (typeof entry === "string") {
      rawPkg = entry.trim();
    } else if (typeof entry === "object") {
      rawPkg = String(entry.APP_PACKAGE || entry.appPackage || entry.packageName || "").trim();
      rawUid = entry.USER_ID !== undefined && entry.USER_ID !== null ? entry.USER_ID : entry.userId;
    }

    if (!rawPkg) return null;
    const slashIdx = rawPkg.indexOf("/");
    let pkgPart = rawPkg;
    let uidPart = rawUid;
    if (slashIdx > 0) {
      pkgPart = rawPkg.slice(0, slashIdx).trim();
      if (uidPart === undefined || uidPart === null) {
        uidPart = rawPkg.slice(slashIdx + 1).trim();
      }
    }

    const normPkg = normalizeScopePackage(pkgPart);
    if (!validatePackageName(normPkg)) return null;

    const parsedUid = uidPart !== undefined && uidPart !== null ? Number(uidPart) : 0;
    const userId = Number.isFinite(parsedUid) ? Math.max(0, Math.floor(parsedUid)) : 0;
    return { packageName: normPkg, userId };
  }

  function buildScopeChecklist(installedApps, scopeEntries) {
    const normalizedApps = ensurePinnedInstalledApps(installedApps);
    const itemsByKey = new Map();
    const baseAppByPkg = new Map();

    for (const app of normalizedApps) {
      const item = {
        packageName: app.packageName,
        userId: 0,
        label: app.label || formatPackageFallbackLabel(app.packageName),
        isSystem: Boolean(app.isSystem),
        pinned: Boolean(app.pinned),
        uid: app.uid !== undefined ? app.uid : null,
        checked: false,
      };
      itemsByKey.set(`${app.packageName}/0`, item);
      baseAppByPkg.set(app.packageName, item);
    }

    if (Array.isArray(scopeEntries)) {
      for (const rawEntry of scopeEntries) {
        const parsed = parseScopeEntryItem(rawEntry);
        if (!parsed) continue;
        const key = `${parsed.packageName}/${parsed.userId}`;
        const existing = itemsByKey.get(key);
        if (existing) {
          existing.checked = true;
          continue;
        }
        const base = baseAppByPkg.get(parsed.packageName);
        itemsByKey.set(key, {
          packageName: parsed.packageName,
          userId: parsed.userId,
          label: base ? base.label : formatPackageFallbackLabel(parsed.packageName),
          isSystem: base
            ? base.isSystem
            : parsed.packageName === "system" || parsed.packageName === "com.android.systemui",
          pinned: base
            ? base.pinned
            : parsed.packageName === "system" || parsed.packageName === "com.android.systemui",
          uid: base ? base.uid : null,
          checked: true,
        });
      }
    }

    return Array.from(itemsByKey.values()).sort((a, b) => {
      if (a.checked !== b.checked) return a.checked ? -1 : 1;
      if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
      if (a.pinned && b.pinned && a.packageName !== b.packageName) {
        if (a.packageName === "system") return -1;
        if (b.packageName === "system") return 1;
      }
      const labelCmp = a.label.toLowerCase().localeCompare(b.label.toLowerCase());
      if (labelCmp !== 0) return labelCmp;
      const pkgCmp = a.packageName.toLowerCase().localeCompare(b.packageName.toLowerCase());
      if (pkgCmp !== 0) return pkgCmp;
      return a.userId - b.userId;
    });
  }

  function filterScopeChecklist(items, filterMode, query) {
    if (!Array.isArray(items)) return [];
    const mode = filterMode === "system" || filterMode === "selected" ? filterMode : "user";
    const q = typeof query === "string" ? query.trim().toLowerCase() : "";

    return items.filter((item) => {
      if (!item || typeof item !== "object") return false;
      if (mode === "selected" && !item.checked) return false;
      if (mode === "system" && !(item.isSystem || item.pinned)) return false;
      if (mode === "user" && !(!item.isSystem || item.pinned || item.checked)) return false;

      if (q) {
        const label = String(item.label || "").toLowerCase();
        const pkg = String(item.packageName || "").toLowerCase();
        if (!label.includes(q) && !pkg.includes(q)) return false;
      }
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

  function evaluateFrameworkHealth(status, probe) {
    const p = probe && typeof probe === "object" ? probe : {};
    const daemonPid = p.daemon_pid ? String(p.daemon_pid) : "";
    const shadowState = p.shadow_state ? String(p.shadow_state) : "--";
    const shadowLeaked = shadowState === "Leaked (Global NS)";

    if (!status || typeof status !== "object") {
      return {
        isActive: false,
        variant: "error",
        title: daemonPid ? "Daemon Unresponsive" : "Vector Daemon Offline",
        reason: daemonPid
          ? "Daemon process is running, but CLI IPC did not respond"
          : "vectord is not running",
      };
    }

    const systemServerAttached = status["System Server Attached"];
    const bridgeConnected = status["Bridge Connected"];
    const sepolicyLoaded = status["SEPolicy Loaded"];
    const dex2oatOk = status["Dex2Oat OK"];
    const explicitActive = status["Active"];

    if (systemServerAttached === false) {
      return {
        isActive: false,
        variant: "error",
        title: "Not Activated (Zygisk Not Injected)",
        reason: "vectord is running, but Vector never reached system_server",
      };
    }

    if (bridgeConnected === false) {
      return {
        isActive: false,
        variant: "error",
        title: "Not Activated (Bridge Disconnected)",
        reason: "Vector reached system_server, but the activity IPC bridge is down",
      };
    }

    if (sepolicyLoaded === false) {
      return {
        isActive: false,
        variant: "warning",
        title: "Degraded (SEPolicy Not Loaded)",
        reason: "SELinux policy patch is missing; hooks may be blocked",
      };
    }

    if (explicitActive === false) {
      return {
        isActive: false,
        variant: "error",
        title: "Vector-SRX Inactive",
        reason: "Framework reported inactive runtime state",
      };
    }

    if (dex2oatOk === false) {
      return {
        isActive: true,
        variant: "warning",
        title: "Degraded (Dex2Oat Wrapper)",
        reason: "Dex2Oat inlining suppression is degraded",
      };
    }

    if (shadowLeaked) {
      return {
        isActive: true,
        variant: "warning",
        title: "Active (Shadow Leak Warning)",
        reason: "Shadow mount detected in PID 1 global namespace",
      };
    }

    return {
      isActive: true,
      variant: "ok",
      title: "Vector-SRX Active",
      reason: "",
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
      "if [ \"$zygisk_impl\" = \"Unknown\" ]; then for p in /proc/[0-9]*; do [ -r \"$p/cmdline\" ] || continue; cmd=$(tr '\\000' ' ' < \"$p/cmdline\" 2>/dev/null); case \"$cmd\" in *zygiskd64*|*zygiskd32*|*zygiskd*) zygisk_impl=\"Built-in Zygisk\"; break;; esac; done; fi",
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
      installedApps: [],
      appLabelMap: new Map(),
      appsLoaded: false,
      appsLoadPromise: null,
      logSource: "framework",
      logQuery: "",
      rawLogText: "",
      logsLoaded: false,
      scopeModulePkg: "",
      scopeEntries: [],
      scopeFilter: "user",
      scopeQuery: "",
      scopeInFlight: new Set(),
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
      el.scopeSummary = byId("scope-summary");
      el.scopeClose = byId("scope-dialog-close");
      el.scopeDone = byId("scope-dialog-done");
      el.scopeSearch = byId("scope-search-input");
      el.scopeManual =
        typeof document.querySelector === "function"
          ? document.querySelector("#scope-dialog .u-scope-manual")
          : null;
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

    function isDialogOpen(dialogEl) {
      if (!dialogEl) return false;
      if (dialogEl.open) return true;
      if (typeof dialogEl.getAttribute === "function") {
        return dialogEl.getAttribute("open") !== null;
      }
      return false;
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

      const health = evaluateFrameworkHealth(status, probe);
      const shadowLeaked = shadowState === "Leaked (Global NS)";

      setHeroVisualState(health.variant);
      el.heroTitle.textContent = health.title;
      if (!status) {
        el.heroSubtitle.textContent = `Module zygisk_vector • ${modVersion}`;
      } else if (health.reason) {
        el.heroSubtitle.textContent = `${health.reason} • v${fwVer || "--"} (${verCode || "--"})`;
      } else {
        const procCount =
          status["Attached Processes"] !== undefined
            ? ` • ${status["Attached Processes"]} hooked`
            : "";
        el.heroSubtitle.textContent = `v${fwVer || "--"} (code ${verCode || "--"})${procCount} • ${modVersion}`;
      }

      el.badgeApi.textContent = `API ${apiVer}`;
      el.badgeApi.className = health.isActive ? "u-badge is-success" : "u-badge is-alert";

      el.badgeZygisk.textContent = zygiskImpl !== "--" ? zygiskImpl : "Zygisk --";
      el.badgeZygisk.className =
        status && status["System Server Attached"] === false ? "u-badge is-alert" : "u-badge";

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

      const filtered = filterModules(
        state.modules,
        state.moduleQuery,
        state.moduleFilter,
        state.appLabelMap
      );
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
        const appName =
          resolveAppLabel(pkg, state.appLabelMap, mod.LABEL || mod.appLabel || mod.label) || pkg;
        const uidText = mod.UID !== undefined && mod.UID !== null ? `UID ${mod.UID}` : "UID --";
        const isEnabled = String(mod.STATUS || "").toLowerCase() === "enabled";

        const row = document.createElement("div");
        row.className = "u-settings-row";

        const body = document.createElement("div");
        body.className = "u-settings-body";

        const title = document.createElement("div");
        title.className = "u-settings-title";
        title.textContent = appName;

        const desc = document.createElement("div");
        desc.className = "u-settings-desc u-mono";
        desc.textContent = `${pkg} • ${uidText} • ${isEnabled ? "Enabled" : "Disabled"}`;

        body.appendChild(title);
        body.appendChild(desc);

        const controls = document.createElement("div");
        controls.className = "u-row-controls";

        const scopeBtn = document.createElement("button");
        scopeBtn.type = "button";
        scopeBtn.className = "u-btn u-btn-outlined";
        scopeBtn.textContent = "Scope";
        scopeBtn.setAttribute("aria-label", `Manage scope for ${appName} (${pkg})`);
        scopeBtn.addEventListener("click", () => openScopeDialog(pkg));

        const toggleBtn = document.createElement("button");
        toggleBtn.type = "button";
        toggleBtn.className = "u-switch";
        toggleBtn.setAttribute("role", "switch");
        toggleBtn.setAttribute("aria-checked", isEnabled ? "true" : "false");
        toggleBtn.setAttribute("aria-label", `Toggle ${appName} (${pkg})`);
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

    function createCheckmarkIcon() {
      if (typeof document.createElementNS === "function") {
        const svgNS = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(svgNS, "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("fill", "none");
        svg.setAttribute("stroke", "currentColor");
        svg.setAttribute("stroke-width", "3");
        svg.setAttribute("stroke-linecap", "round");
        svg.setAttribute("stroke-linejoin", "round");
        svg.setAttribute("aria-hidden", "true");

        const path = document.createElementNS(svgNS, "path");
        path.setAttribute("d", "M5 13l4 4L19 7");
        svg.appendChild(path);
        return svg;
      }

      const fallback = document.createElement("span");
      fallback.textContent = "\u2713";
      return fallback;
    }

    function updateScopeSummary(items) {
      if (!el.scopeSummary) return;
      const list = Array.isArray(items) ? items : [];
      const selectedCount = list.filter((item) => Boolean(item && item.checked)).length;
      el.scopeSummary.textContent = `${selectedCount} selected`;
    }

    function renderScopeList() {
      if (!el.scopeList) return;

      const allItems = buildScopeChecklist(state.installedApps, state.scopeEntries);
      updateScopeSummary(allItems);

      const visibleItems = filterScopeChecklist(allItems, state.scopeFilter, state.scopeQuery);
      if (visibleItems.length === 0) {
        let msg = "No target applications available.";
        if (state.scopeQuery.trim()) {
          msg = "No applications match your filter.";
        } else if (state.scopeFilter === "selected") {
          msg = "No applications selected in this module's scope.";
        }
        el.scopeList.replaceChildren(createEmptyRow(msg));
        return;
      }

      const fragment = document.createDocumentFragment();
      for (const item of visibleItems) {
        const listItem = document.createElement("div");
        listItem.className = "u-scope-listitem";
        listItem.setAttribute("role", "listitem");

        const itemKey = `${item.packageName}/${item.userId}`;
        const row = document.createElement("button");
        row.type = "button";
        row.className = "u-check-row";
        row.setAttribute("role", "checkbox");
        row.setAttribute("aria-checked", item.checked ? "true" : "false");
        if (state.scopeInFlight.has(itemKey)) {
          row.disabled = true;
          row.setAttribute("aria-busy", "true");
        }

        const cbWrap = document.createElement("span");
        cbWrap.className = "u-checkbox-wrap";
        cbWrap.setAttribute("aria-hidden", "true");

        const cbBox = document.createElement("span");
        cbBox.className = "u-checkbox";
        cbBox.appendChild(createCheckmarkIcon());
        cbWrap.appendChild(cbBox);

        const body = document.createElement("span");
        body.className = "u-check-body";

        const titleRow = document.createElement("span");
        titleRow.className = "u-check-title-row";

        const nameEl = document.createElement("span");
        nameEl.className = "u-check-name";
        nameEl.textContent = item.label || item.packageName;
        titleRow.appendChild(nameEl);

        if (item.isSystem) {
          const sysChip = document.createElement("span");
          sysChip.className = "u-chip-system";
          sysChip.textContent = "System";
          titleRow.appendChild(sysChip);
        }

        const pkgEl = document.createElement("span");
        pkgEl.className = "u-check-pkg";
        pkgEl.textContent =
          item.userId > 0 ? `${item.packageName} • User ${item.userId}` : item.packageName;

        body.appendChild(titleRow);
        body.appendChild(pkgEl);

        row.appendChild(cbWrap);
        row.appendChild(body);
        row.addEventListener("click", () => toggleScopeItem(item, row));

        listItem.appendChild(row);
        fragment.appendChild(listItem);
      }

      el.scopeList.replaceChildren(fragment);
    }

    // ==================== Data Loaders & Mutations ====================

    function commitInstalledApps(rawEntries) {
      const finalApps = ensurePinnedInstalledApps(rawEntries);
      const labelMap = new Map();
      for (const app of finalApps) {
        labelMap.set(app.packageName, app.label);
      }
      labelMap.set("android", "System Framework");

      state.installedApps = finalApps;
      state.appLabelMap = labelMap;
      state.appsLoaded = true;

      if (state.modulesLoaded) {
        renderModules();
      }
      if (isDialogOpen(el.scopeDialog) && state.scopeModulePkg) {
        updateScopeTitle(state.scopeModulePkg);
        renderScopeList();
      }
      return finalApps;
    }

    function readAppsFromNativeKsuBridge() {
      if (typeof window === "undefined" || !window.ksu) return null;

      const bridgeCandidates = [];
      if (typeof window.ksu.pm === "function") {
        try {
          const pmObj = window.ksu.pm();
          if (pmObj) bridgeCandidates.push(pmObj);
        } catch (_) {}
      }
      bridgeCandidates.push(window.ksu);

      for (const bridge of bridgeCandidates) {
        if (!bridge || typeof bridge.listPackages !== "function") continue;
        try {
          const rawList = bridge.listPackages("all");
          const parsedList = parseBridgeJsonValue(rawList);
          if (!Array.isArray(parsedList) || parsedList.length === 0) continue;

          const pkgNames = [];
          const seen = new Set();
          for (const item of parsedList) {
            const pkg =
              typeof item === "string"
                ? item.trim()
                : String((item && (item.packageName || item.pkg)) || "").trim();
            if (!pkg || !validatePackageName(pkg) || seen.has(pkg)) continue;
            seen.add(pkg);
            pkgNames.push(pkg);
          }
          if (pkgNames.length === 0) continue;

          const infoByPkg = new Map();
          if (typeof bridge.getPackagesInfo === "function") {
            const CHUNK_SIZE = 100;
            for (let i = 0; i < pkgNames.length; i += CHUNK_SIZE) {
              const batch = pkgNames.slice(i, i + CHUNK_SIZE);
              try {
                const rawInfo = bridge.getPackagesInfo(JSON.stringify(batch));
                const parsedInfo = parseBridgeJsonValue(rawInfo);
                if (Array.isArray(parsedInfo)) {
                  for (const info of parsedInfo) {
                    if (!info || typeof info !== "object") continue;
                    const p = String(info.packageName || "").trim();
                    if (p) infoByPkg.set(p, info);
                  }
                }
              } catch (_) {}
            }
          }

          return pkgNames.map((rawPkg) => {
            const info = infoByPkg.get(rawPkg);
            const normPkg = normalizeScopePackage(rawPkg);
            const rawLabel = info ? String(info.appLabel || info.label || "").trim() : "";
            const isSys =
              info && typeof info.isSystem === "boolean"
                ? info.isSystem
                : normPkg === "system" || normPkg === "com.android.systemui";
            const uid =
              info && info.uid !== undefined && info.uid !== null && Number.isFinite(Number(info.uid))
                ? Number(info.uid)
                : null;
            return {
              packageName: normPkg,
              label: rawLabel || formatPackageFallbackLabel(normPkg),
              isSystem: isSys,
              uid,
            };
          });
        } catch (_) {}
      }

      return null;
    }

    async function loadInstalledApps(force) {
      state.previewMode = !hasRootBridge();
      if (state.previewMode) {
        return commitInstalledApps(PREVIEW_INSTALLED_APPS);
      }

      if (state.appsLoaded && !force && state.installedApps.length > 0) {
        return state.installedApps;
      }

      if (state.appsLoadPromise) {
        return state.appsLoadPromise;
      }

      state.appsLoadPromise = (async () => {
        let entries = readAppsFromNativeKsuBridge();
        if (!Array.isArray(entries) || entries.length === 0) {
          const pmRes = await execShell("pm list packages -3; echo '---SYS---'; pm list packages -s", {
            timeoutMs: 15000,
          });
          entries = parsePmPackageList(pmRes.stdout);
        }
        return commitInstalledApps(entries);
      })();

      try {
        return await state.appsLoadPromise;
      } finally {
        state.appsLoadPromise = null;
      }
    }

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

      if (!state.appsLoaded) {
        void loadInstalledApps();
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

      const appName = resolveAppLabel(pkg, state.appLabelMap) || pkg;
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
        showToast(`${appName} ${enable ? "enabled" : "disabled"}`);
      } else {
        if (switchEl) {
          switchEl.setAttribute("aria-checked", enable ? "false" : "true");
        }
        showToast(res.error || `Failed to ${action} ${appName}`);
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

    function setScopeFilter(mode) {
      const normalized = mode === "system" || mode === "selected" ? mode : "user";
      state.scopeFilter = normalized;
      if (typeof document !== "undefined" && typeof document.querySelectorAll === "function") {
        document.querySelectorAll("[data-scope-filter]").forEach((btn) => {
          btn.setAttribute(
            "aria-pressed",
            btn.getAttribute("data-scope-filter") === normalized ? "true" : "false"
          );
        });
      }
      renderScopeList();
    }

    function updateScopeTitle(pkg) {
      if (!el.scopeTitle) return;
      const appName = resolveAppLabel(pkg, state.appLabelMap);
      el.scopeTitle.textContent = appName && appName !== pkg ? `Scope • ${appName}` : `Scope • ${pkg}`;
    }

    async function openScopeDialog(pkg) {
      if (!validatePackageName(pkg)) {
        showToast("Invalid module package name");
        return;
      }

      state.scopeModulePkg = pkg;
      state.scopeEntries = [];
      state.scopeFilter = "user";
      state.scopeQuery = "";
      state.scopeInFlight.clear();

      updateScopeTitle(pkg);
      if (el.scopeSummary) el.scopeSummary.textContent = "Loading…";
      if (el.scopeSearch) el.scopeSearch.value = "";
      if (el.scopeInput) el.scopeInput.value = "";
      if (el.scopeManual) {
        el.scopeManual.open = false;
        if (typeof el.scopeManual.removeAttribute === "function") {
          el.scopeManual.removeAttribute("open");
        }
      }
      if (typeof document !== "undefined" && typeof document.querySelectorAll === "function") {
        document.querySelectorAll("[data-scope-filter]").forEach((btn) => {
          btn.setAttribute(
            "aria-pressed",
            btn.getAttribute("data-scope-filter") === "user" ? "true" : "false"
          );
        });
      }
      if (el.scopeError) {
        el.scopeError.setAttribute("hidden", "");
        el.scopeError.textContent = "";
      }
      if (el.scopeList) {
        el.scopeList.replaceChildren(createEmptyRow("Loading module scope…"));
      }
      openDialog(el.scopeDialog);

      state.previewMode = !hasRootBridge();
      if (state.previewMode) {
        await loadInstalledApps();
        state.scopeEntries = [
          { APP_PACKAGE: "system", USER_ID: 0 },
          { APP_PACKAGE: "com.google.android.youtube", USER_ID: 0 },
        ];
        updateScopeTitle(pkg);
        renderScopeList();
        return;
      }

      await Promise.all([loadInstalledApps(), refreshScopeList()]);
      if (state.scopeModulePkg === pkg) {
        updateScopeTitle(pkg);
      }
    }

    async function refreshScopeList() {
      const pkg = state.scopeModulePkg;
      if (!validatePackageName(pkg)) return;

      const res = await execCliJson(["scope", "ls", pkg]);
      if (state.scopeModulePkg !== pkg) return;

      if (res.success && Array.isArray(res.data)) {
        state.scopeEntries = res.data;
        if (el.scopeError) {
          el.scopeError.setAttribute("hidden", "");
          el.scopeError.textContent = "";
        }
        renderScopeList();
      } else {
        state.scopeEntries = [];
        renderScopeList();
        if (el.scopeError) {
          el.scopeError.textContent = res.error || "Failed to load module scope";
          el.scopeError.removeAttribute("hidden");
        }
      }
    }

    function isScopeEntrySelected(entries, normPkg, userId) {
      if (!Array.isArray(entries)) return false;
      for (const entry of entries) {
        const parsed = parseScopeEntryItem(entry);
        if (parsed && parsed.packageName === normPkg && parsed.userId === userId) {
          return true;
        }
      }
      return false;
    }

    async function toggleScopeItem(item, rowEl) {
      if (!item || typeof item !== "object") return;
      const normPkg = normalizeScopePackage(item.packageName);
      const uid = Number.isFinite(Number(item.userId)) ? Math.max(0, Math.floor(Number(item.userId))) : 0;
      const activeModPkg = state.scopeModulePkg;

      if (!validatePackageName(activeModPkg) || !validatePackageName(normPkg)) {
        showToast("Invalid scope target");
        return;
      }

      const itemKey = `${normPkg}/${uid}`;
      if (state.scopeInFlight.has(itemKey)) return;

      const prevChecked = isScopeEntrySelected(state.scopeEntries, normPkg, uid);
      const nextChecked = !prevChecked;
      const target = uid === 0 || normPkg === "system" ? normPkg : `${normPkg}/${uid}`;

      state.scopeInFlight.add(itemKey);
      if (rowEl) {
        rowEl.disabled = true;
        rowEl.setAttribute("aria-busy", "true");
        rowEl.setAttribute("aria-checked", nextChecked ? "true" : "false");
      }

      let res;
      if (state.previewMode) {
        res = { success: true };
      } else {
        res = await execCliJson(["scope", nextChecked ? "add" : "rm", activeModPkg, target]);
      }

      state.scopeInFlight.delete(itemKey);
      if (rowEl) {
        rowEl.disabled = false;
        rowEl.removeAttribute("aria-busy");
      }

      if (state.scopeModulePkg !== activeModPkg) return;

      if (res.success) {
        const nextEntries = state.scopeEntries.filter((entry) => {
          const parsed = parseScopeEntryItem(entry);
          return !(parsed && parsed.packageName === normPkg && parsed.userId === uid);
        });
        if (nextChecked) {
          nextEntries.push({ APP_PACKAGE: normPkg, USER_ID: uid });
        }
        state.scopeEntries = nextEntries;
        item.checked = nextChecked;

        if (el.scopeError) {
          el.scopeError.setAttribute("hidden", "");
          el.scopeError.textContent = "";
        }

        const updatedChecklist = buildScopeChecklist(state.installedApps, state.scopeEntries);
        updateScopeSummary(updatedChecklist);

        if (state.scopeFilter === "selected") {
          renderScopeList();
        }
        if (state.previewMode) {
          showToast(`Preview Mode: ${nextChecked ? "selected" : "unselected"} ${item.label || normPkg}`);
        }
      } else {
        item.checked = prevChecked;
        if (rowEl) {
          rowEl.setAttribute("aria-checked", prevChecked ? "true" : "false");
        }
        const errMsg = res.error || `Failed to ${nextChecked ? "add" : "remove"} ${target}`;
        if (el.scopeError) {
          el.scopeError.textContent = errMsg;
          el.scopeError.removeAttribute("hidden");
        }
        showToast(errMsg);
      }
    }

    async function addScopeEntry(rawTarget) {
      const raw = String(rawTarget || "").trim();
      if (!validateScopeTarget(raw)) {
        if (el.scopeError) {
          el.scopeError.textContent =
            "Invalid target. Use package.name or package.name/userId (letters, digits, '.', '_').";
          el.scopeError.removeAttribute("hidden");
        }
        return;
      }
      if (state.previewMode) {
        showToast("Root bridge unavailable in browser preview");
        return;
      }
      if (!validatePackageName(state.scopeModulePkg)) return;

      const slashIdx = raw.indexOf("/");
      const normPkg = normalizeScopePackage(slashIdx > 0 ? raw.slice(0, slashIdx) : raw);
      const uidSuffix = slashIdx > 0 ? raw.slice(slashIdx + 1) : "";
      const target =
        slashIdx > 0 && !(normPkg === "system" && uidSuffix === "0")
          ? `${normPkg}/${uidSuffix}`
          : normPkg;

      if (el.scopeAddBtn) el.scopeAddBtn.disabled = true;
      if (el.scopeError) el.scopeError.setAttribute("hidden", "");
      const res = await execCliJson(["scope", "add", state.scopeModulePkg, target]);
      if (el.scopeAddBtn) el.scopeAddBtn.disabled = false;

      if (res.success) {
        if (el.scopeInput) el.scopeInput.value = "";
        showToast(`Added ${target} to scope`);
        await refreshScopeList();
      } else if (el.scopeError) {
        el.scopeError.textContent = res.error || "Failed to add scope target";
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
        if (!state.appsLoaded) {
          void loadInstalledApps();
        }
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
      if (el.scopeSearch) {
        el.scopeSearch.addEventListener("input", () => {
          state.scopeQuery = el.scopeSearch.value;
          renderScopeList();
        });
      }
      document.querySelectorAll("[data-scope-filter]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const mode = btn.getAttribute("data-scope-filter") || "user";
          setScopeFilter(mode);
        });
      });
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
      loadInstalledApps,
      loadLogs,
      openScopeDialog,
      setScopeFilter,
      toggleScopeItem,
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
    formatPackageFallbackLabel,
    normalizeScopePackage,
    buildScopeChecklist,
    filterScopeChecklist,
    evaluateFrameworkHealth,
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
