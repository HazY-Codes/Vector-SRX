# KernelSU / APatch WebUI Host Tests

`run_tests.py` verifies `zygisk/module/webroot/` packaging parity, Stock Universal Dynamic Theming v3.0.0 tokens, static security invariants, and JavaScript behavior without requiring an Android device:

```bash
python3 tests/webui/run_tests.py
```

Covers:
1. **Packaging & Extraction Parity:** Confirms `index.html`, `styles.css`, `theme.js`, `app.js`, and `icon.svg` exist, are non-empty, and are extracted via SHA-256 verified `extract` in `zygisk/module/customize.sh` with `$MODPATH/webroot` created.
2. **Stock Universal Dynamic Theming v3.0.0 & Accessibility:** Asserts KernelSU Monet CSS variable bridging (`mui.kernelsu.org/internal/colors.css`, `--surface`, `--primary`, `--surfaceContainer`), Cool-Slate + Periwinkle Light/Dark fallback tokens, `prefers-color-scheme: dark`, `prefers-reduced-motion: reduce`, `44px` touch targets, `role="switch"`, `<dialog`, `aria-current="page"`, and theme/dynamic-color controls.
3. **Security Static Guards:** Rejects `.innerHTML`, `eval(`, and `new Function` in `app.js` and `theme.js`.
4. **Node.js Syntax & Behavioral Unit Tests** (when `node` is on `PATH`): Runs `node --check` on `theme.js` and `app.js`, tests `shellQuote`, `validatePackageName`, `validateScopeTarget`, `parseModuleProp`, `parseCliJson`, `filterModules`, and `tailLines` from `app.js`, and tests `system` -> `light` -> `dark` -> `system` cycling and `dynamicColor` toggling in `theme.js` with a lightweight `localStorage`/`document` mock.
