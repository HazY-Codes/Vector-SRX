/**
 * Vector-SRX Dynamic Theme Controller (v3.0.0)
 * Manages 3-state theme mode ("system" | "light" | "dark"), optional dynamic
 * Monet color bridging, localStorage persistence, and live system-theme sync.
 * Safe to import in browser WebViews and Node.js unit-test environments.
 */
(function (global) {
  "use strict";

  const STORAGE_MODE_KEY = "vector_srx_theme_mode";
  const STORAGE_DYNAMIC_KEY = "vector_srx_dynamic_color";
  const MODES = ["system", "light", "dark"];
  const MODE_LABELS = {
    system: "Follow System",
    light: "Light",
    dark: "Dark",
  };

  function getStorage() {
    try {
      if (typeof window !== "undefined" && window && window.localStorage) {
        return window.localStorage;
      }
      if (global && global.localStorage) {
        return global.localStorage;
      }
    } catch (_) {}
    return null;
  }

  function getMediaQuery() {
    try {
      if (typeof window !== "undefined" && window && typeof window.matchMedia === "function") {
        return window.matchMedia("(prefers-color-scheme: dark)");
      }
      if (global && typeof global.matchMedia === "function") {
        return global.matchMedia("(prefers-color-scheme: dark)");
      }
    } catch (_) {}
    return null;
  }

  function getRootElement() {
    if (typeof document === "undefined" || !document) return null;
    return document.documentElement || null;
  }

  const mediaQuery = getMediaQuery();

  function readMode() {
    try {
      const storage = getStorage();
      if (!storage || typeof storage.getItem !== "function") return "system";
      const saved = storage.getItem(STORAGE_MODE_KEY);
      return MODES.includes(saved) ? saved : "system";
    } catch (_) {
      return "system";
    }
  }

  function readDynamicColor() {
    try {
      const storage = getStorage();
      if (!storage || typeof storage.getItem !== "function") return true;
      const saved = storage.getItem(STORAGE_DYNAMIC_KEY);
      return saved === null ? true : saved === "true";
    } catch (_) {
      return true;
    }
  }

  function resolveEffectiveTheme(mode) {
    if (mode === "light" || mode === "dark") return mode;
    const mq = mediaQuery || getMediaQuery();
    return mq && mq.matches ? "dark" : "light";
  }

  function applyState(mode, dynamicColor) {
    const root = getRootElement();
    if (root && typeof root.setAttribute === "function") {
      root.setAttribute("data-theme", mode);
      root.setAttribute("data-effective-theme", resolveEffectiveTheme(mode));
      root.setAttribute("data-dynamic-color", dynamicColor ? "true" : "false");
    }

    if (typeof document === "undefined" || !document || typeof document.querySelectorAll !== "function") {
      return;
    }

    document.querySelectorAll("[data-theme-cycle]").forEach((btn) => {
      const next = MODES[(MODES.indexOf(mode) + 1) % MODES.length];
      btn.setAttribute("data-current-mode", mode);
      btn.setAttribute(
        "aria-label",
        `Theme: ${MODE_LABELS[mode]}. Tap to switch to ${MODE_LABELS[next]}.`
      );
      btn.setAttribute("title", `Theme: ${MODE_LABELS[mode]}`);

      if (typeof btn.querySelectorAll === "function") {
        btn.querySelectorAll("[data-theme-icon]").forEach((icon) => {
          const iconMode = icon.getAttribute("data-theme-icon");
          if (iconMode === mode) {
            icon.removeAttribute("hidden");
          } else {
            icon.setAttribute("hidden", "");
          }
        });
      }
    });

    document.querySelectorAll("[data-theme-option]").forEach((btn) => {
      const opt = btn.getAttribute("data-theme-option");
      btn.setAttribute("aria-pressed", opt === mode ? "true" : "false");
    });

    document.querySelectorAll("[data-dynamic-color-toggle]").forEach((el) => {
      el.setAttribute("aria-checked", dynamicColor ? "true" : "false");
    });
  }

  let currentMode = readMode();
  let currentDynamic = readDynamicColor();
  applyState(currentMode, currentDynamic);

  const controller = {
    STORAGE_MODE_KEY,
    STORAGE_DYNAMIC_KEY,
    MODES: MODES.slice(),
    getMode: () => currentMode,
    getEffectiveTheme: () => resolveEffectiveTheme(currentMode),
    isDynamicColorEnabled: () => currentDynamic,

    setMode(mode) {
      if (!MODES.includes(mode)) return;
      currentMode = mode;
      try {
        const storage = getStorage();
        if (storage && typeof storage.setItem === "function") {
          storage.setItem(STORAGE_MODE_KEY, mode);
        }
      } catch (_) {}
      applyState(currentMode, currentDynamic);
    },

    cycleMode() {
      const next = MODES[(MODES.indexOf(currentMode) + 1) % MODES.length];
      this.setMode(next);
      return next;
    },

    setDynamicColor(enabled) {
      currentDynamic = enabled === "false" ? false : Boolean(enabled);
      try {
        const storage = getStorage();
        if (storage && typeof storage.setItem === "function") {
          storage.setItem(STORAGE_DYNAMIC_KEY, String(currentDynamic));
        }
      } catch (_) {}
      applyState(currentMode, currentDynamic);
    },

    bindControls() {
      if (typeof document === "undefined" || !document || typeof document.querySelectorAll !== "function") {
        applyState(currentMode, currentDynamic);
        return;
      }

      document.querySelectorAll("[data-theme-cycle]").forEach((btn) => {
        if (typeof btn.getAttribute === "function" && btn.getAttribute("data-theme-bound") === "1") {
          return;
        }
        if (typeof btn.setAttribute === "function") {
          btn.setAttribute("data-theme-bound", "1");
        }
        if (typeof btn.addEventListener === "function") {
          btn.addEventListener("click", () => this.cycleMode());
        }
      });

      document.querySelectorAll("[data-theme-option]").forEach((btn) => {
        if (typeof btn.getAttribute === "function" && btn.getAttribute("data-theme-bound") === "1") {
          return;
        }
        if (typeof btn.setAttribute === "function") {
          btn.setAttribute("data-theme-bound", "1");
        }
        if (typeof btn.addEventListener === "function") {
          btn.addEventListener("click", () => {
            const opt = btn.getAttribute("data-theme-option");
            if (opt) this.setMode(opt);
          });
        }
      });

      document.querySelectorAll("[data-dynamic-color-toggle]").forEach((el) => {
        if (typeof el.getAttribute === "function" && el.getAttribute("data-theme-bound") === "1") {
          return;
        }
        if (typeof el.setAttribute === "function") {
          el.setAttribute("data-theme-bound", "1");
        }
        if (typeof el.addEventListener === "function") {
          el.addEventListener("click", () => this.setDynamicColor(!currentDynamic));
        }
      });

      applyState(currentMode, currentDynamic);
    },
  };

  if (mediaQuery && typeof mediaQuery.addEventListener === "function") {
    mediaQuery.addEventListener("change", () => {
      if (currentMode === "system") {
        applyState(currentMode, currentDynamic);
      }
    });
  }

  if (typeof document !== "undefined" && document) {
    if (document.readyState === "loading" && typeof document.addEventListener === "function") {
      document.addEventListener("DOMContentLoaded", () => controller.bindControls());
    } else {
      controller.bindControls();
    }
  }

  if (typeof window !== "undefined" && window) {
    window.VectorThemeController = controller;
  } else if (global) {
    global.VectorThemeController = controller;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = controller;
  }
})(typeof window !== "undefined" ? window : globalThis);
