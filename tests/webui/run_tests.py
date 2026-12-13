#!/usr/bin/env python3
"""Host regression tests for the Vector-SRX KernelSU/APatch WebUI."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
WEBROOT_DIR = ROOT / 'zygisk/module/webroot'
CUSTOMIZE_SH = ROOT / 'zygisk/module/customize.sh'

EXPECTED_WEBROOT_FILES = (
    'index.html',
    'styles.css',
    'theme.js',
    'app.js',
    'icon.svg',
)

NODE_HARNESS_JS = r"""
"use strict";
const assert = require("assert").strict;

const appPath = process.argv[2];
const themePath = process.argv[3];

const app = require(appPath);

// 1. shellQuote
assert.equal(app.shellQuote("plain"), "'plain'");
assert.equal(app.shellQuote("hello world"), "'hello world'");
assert.equal(app.shellQuote("foo; rm -rf /"), "'foo; rm -rf /'");
assert.equal(app.shellQuote("a'b"), "'a'\\''b'");
assert.equal(app.shellQuote(""), "''");
assert.throws(() => app.shellQuote(null), TypeError);
assert.throws(() => app.shellQuote(undefined), TypeError);
assert.throws(() => app.shellQuote("bad\0arg"), /NUL/);

// 2. validatePackageName
assert.equal(app.validatePackageName("org.matrix.vector.manager"), true);
assert.equal(app.validatePackageName("com.example_1.app"), true);
assert.equal(app.validatePackageName("foo; rm -rf /"), false);
assert.equal(app.validatePackageName("../x"), false);
assert.equal(app.validatePackageName("com.example..bad"), false);
assert.equal(app.validatePackageName(""), false);
assert.equal(app.validatePackageName("com.example/0"), false);
assert.equal(app.validatePackageName(null), false);

// 3. validateScopeTarget
assert.equal(app.validateScopeTarget("com.example/0"), true);
assert.equal(app.validateScopeTarget("com.example/10"), true);
assert.equal(app.validateScopeTarget("system"), true);
assert.equal(app.validateScopeTarget("a/b"), false);
assert.equal(app.validateScopeTarget("com.x;id"), false);
assert.equal(app.validateScopeTarget("../system"), false);
assert.equal(app.validateScopeTarget("com.example/"), false);
assert.equal(app.validateScopeTarget(""), false);

// 4. parseModuleProp
const parsedProp = app.parseModuleProp(
  "# comment\r\nid=zygisk_vector\r\nname = Vector-SRX\nversion=v2.2.1 (100)\ndescription=a=b\nmalformed\n"
);
assert.deepEqual(parsedProp, {
  id: "zygisk_vector",
  name: "Vector-SRX",
  version: "v2.2.1 (100)",
  description: "a=b",
});
assert.deepEqual(app.parseModuleProp(""), {});
assert.deepEqual(app.parseModuleProp(null), {});

// 5. parseCliJson
assert.deepEqual(
  app.parseCliJson('{"success":true,"data":[{"PACKAGE":"org.foo"}],"error":null}'),
  { success: true, data: [{ PACKAGE: "org.foo" }], error: null }
);
assert.deepEqual(
  app.parseCliJson('{"success":false,"error":"daemon offline"}'),
  { success: false, data: null, error: "daemon offline" }
);
assert.deepEqual(
  app.parseCliJson('{"API Version":102}'),
  { success: true, data: { "API Version": 102 }, error: null }
);
assert.deepEqual(
  app.parseCliJson('WARN: banner\n[{"PACKAGE":"com.a"}]\n'),
  { success: true, data: [{ PACKAGE: "com.a" }], error: null }
);
const emptyCli = app.parseCliJson("   ");
assert.equal(emptyCli.success, false);
assert.equal(emptyCli.data, null);
const invalidCli = app.parseCliJson("not json");
assert.equal(invalidCli.success, false);
assert.equal(invalidCli.data, null);

// 6. filterModules
const sampleMods = [
  { PACKAGE: "com.alpha.hook", STATUS: "enabled", UID: 10101 },
  { PACKAGE: "org.beta.tweak", STATUS: "disabled", UID: 10102 },
  { packageName: "com.gamma.extra", enabled: true, UID: 10103 },
];
assert.equal(app.filterModules(sampleMods, "", "all").length, 3);
assert.deepEqual(
  app.filterModules(sampleMods, "", "enabled").map((m) => m.PACKAGE || m.packageName),
  ["com.alpha.hook", "com.gamma.extra"]
);
assert.deepEqual(
  app.filterModules(sampleMods, "", "disabled").map((m) => m.PACKAGE || m.packageName),
  ["org.beta.tweak"]
);
assert.deepEqual(
  app.filterModules(sampleMods, "ALPHA", "all").map((m) => m.PACKAGE || m.packageName),
  ["com.alpha.hook"]
);
assert.deepEqual(app.filterModules(sampleMods, "beta", "enabled"), []);
assert.deepEqual(app.filterModules(null, "", "all"), []);

// 7. tailLines
assert.equal(app.tailLines("l1\nl2\nl3\nl4\n", 2), "l3\nl4");
assert.equal(app.tailLines("a\r\nb\r\nc", 5), "a\nb\nc");
assert.equal(app.tailLines("a\nb", 0), "");
assert.equal(app.tailLines("", 10), "");

// 8. theme.js mode cycling and dynamicColor toggle with lightweight DOM/localStorage mock
function makeMockElement(initialAttrs) {
  const attrs = new Map(Object.entries(initialAttrs || {}));
  const listeners = new Map();
  const children = [];
  return {
    _children: children,
    getAttribute(k) {
      return attrs.has(k) ? attrs.get(k) : null;
    },
    setAttribute(k, v) {
      attrs.set(k, String(v));
    },
    removeAttribute(k) {
      attrs.delete(k);
    },
    addEventListener(evt, fn) {
      if (!listeners.has(evt)) listeners.set(evt, []);
      listeners.get(evt).push(fn);
    },
    click() {
      for (const fn of listeners.get("click") || []) {
        fn({ target: this });
      }
    },
    querySelectorAll(sel) {
      if (sel === "[data-theme-icon]") return children;
      return [];
    },
  };
}

const store = new Map();
const storageMock = {
  getItem(k) {
    return store.has(k) ? store.get(k) : null;
  },
  setItem(k, v) {
    store.set(k, String(v));
  },
  removeItem(k) {
    store.delete(k);
  },
};

const rootEl = makeMockElement();
const cycleBtn = makeMockElement({ "data-theme-cycle": "" });
const iconSystem = makeMockElement({ "data-theme-icon": "system" });
const iconLight = makeMockElement({ "data-theme-icon": "light", hidden: "" });
const iconDark = makeMockElement({ "data-theme-icon": "dark", hidden: "" });
cycleBtn._children.push(iconSystem, iconLight, iconDark);

const optSystem = makeMockElement({ "data-theme-option": "system" });
const optLight = makeMockElement({ "data-theme-option": "light" });
const optDark = makeMockElement({ "data-theme-option": "dark" });
const dynToggle = makeMockElement({ "data-dynamic-color-toggle": "", role: "switch" });

let mqMatches = true;
const mqListeners = [];
const mqMock = {
  get matches() {
    return mqMatches;
  },
  addEventListener(evt, fn) {
    if (evt === "change") mqListeners.push(fn);
  },
};

globalThis.localStorage = storageMock;
globalThis.matchMedia = () => mqMock;
globalThis.document = {
  readyState: "complete",
  documentElement: rootEl,
  addEventListener() {},
  querySelectorAll(sel) {
    if (sel === "[data-theme-cycle]") return [cycleBtn];
    if (sel === "[data-theme-option]") return [optSystem, optLight, optDark];
    if (sel === "[data-dynamic-color-toggle]") return [dynToggle];
    return [];
  },
};

try {
  const theme = require(themePath);

  assert.equal(theme.getMode(), "system");
  assert.equal(theme.getEffectiveTheme(), "dark");
  assert.equal(theme.isDynamicColorEnabled(), true);
  assert.equal(rootEl.getAttribute("data-theme"), "system");
  assert.equal(rootEl.getAttribute("data-effective-theme"), "dark");
  assert.equal(rootEl.getAttribute("data-dynamic-color"), "true");
  assert.equal(optSystem.getAttribute("aria-pressed"), "true");
  assert.equal(dynToggle.getAttribute("aria-checked"), "true");

  // system -> light -> dark -> system
  assert.equal(theme.cycleMode(), "light");
  assert.equal(theme.getMode(), "light");
  assert.equal(theme.getEffectiveTheme(), "light");
  assert.equal(rootEl.getAttribute("data-theme"), "light");
  assert.equal(storageMock.getItem(theme.STORAGE_MODE_KEY), "light");
  assert.equal(optLight.getAttribute("aria-pressed"), "true");
  assert.equal(optSystem.getAttribute("aria-pressed"), "false");
  assert.equal(iconLight.getAttribute("hidden"), null);
  assert.equal(iconSystem.getAttribute("hidden"), "");

  cycleBtn.click();
  assert.equal(theme.getMode(), "dark");
  assert.equal(theme.getEffectiveTheme(), "dark");
  assert.equal(rootEl.getAttribute("data-theme"), "dark");
  assert.equal(storageMock.getItem(theme.STORAGE_MODE_KEY), "dark");
  assert.equal(optDark.getAttribute("aria-pressed"), "true");

  cycleBtn.click();
  assert.equal(theme.getMode(), "system");
  assert.equal(rootEl.getAttribute("data-theme"), "system");
  assert.equal(storageMock.getItem(theme.STORAGE_MODE_KEY), "system");

  // Live prefers-color-scheme sync while in "system" mode
  mqMatches = false;
  for (const fn of mqListeners) fn();
  assert.equal(theme.getEffectiveTheme(), "light");
  assert.equal(rootEl.getAttribute("data-effective-theme"), "light");

  // Dynamic color toggle via click
  dynToggle.click();
  assert.equal(theme.isDynamicColorEnabled(), false);
  assert.equal(rootEl.getAttribute("data-dynamic-color"), "false");
  assert.equal(dynToggle.getAttribute("aria-checked"), "false");
  assert.equal(storageMock.getItem(theme.STORAGE_DYNAMIC_KEY), "false");

  dynToggle.click();
  assert.equal(theme.isDynamicColorEnabled(), true);
  assert.equal(rootEl.getAttribute("data-dynamic-color"), "true");
  assert.equal(dynToggle.getAttribute("aria-checked"), "true");
  assert.equal(storageMock.getItem(theme.STORAGE_DYNAMIC_KEY), "true");

  // Persistence across module re-load
  theme.setMode("dark");
  theme.setDynamicColor(false);
  delete require.cache[require.resolve(themePath)];
  const reloadedTheme = require(themePath);
  assert.equal(reloadedTheme.getMode(), "dark");
  assert.equal(reloadedTheme.isDynamicColorEnabled(), false);
  assert.equal(rootEl.getAttribute("data-theme"), "dark");
  assert.equal(rootEl.getAttribute("data-dynamic-color"), "false");
} finally {
  delete globalThis.document;
  delete globalThis.localStorage;
  delete globalThis.matchMedia;
}

console.log("PASS webui JS harness: app.js helpers & theme.js state cycling verified");
"""


def check_packaging_and_extraction_parity() -> bool:
    """Verify every expected WebUI file exists, is non-empty, and is extracted in customize.sh."""
    assert WEBROOT_DIR.is_dir(), f'Missing WebUI directory: {WEBROOT_DIR}'

    actual_files = sorted(
        p.relative_to(WEBROOT_DIR).as_posix()
        for p in WEBROOT_DIR.rglob('*')
        if p.is_file()
    )
    assert actual_files == sorted(EXPECTED_WEBROOT_FILES), (
        f'WebUI file mismatch: expected {sorted(EXPECTED_WEBROOT_FILES)}, got {actual_files}'
    )

    for rel in EXPECTED_WEBROOT_FILES:
        fpath = WEBROOT_DIR / rel
        assert fpath.is_file() and fpath.stat().st_size > 0, f'Empty or missing WebUI file: {fpath}'

    icon_svg = (WEBROOT_DIR / 'icon.svg').read_text(encoding='utf-8')
    root_el = ET.fromstring(icon_svg)
    assert root_el.tag.endswith('svg'), f'Unexpected icon.svg root tag: {root_el.tag}'

    customize = CUSTOMIZE_SH.read_text(encoding='utf-8')
    non_comment_lines = '\n'.join(
        line for line in customize.splitlines() if not line.lstrip().startswith('#')
    )
    assert 'mkdir -p "$MODPATH/webroot"' in non_comment_lines, (
        'zygisk/module/customize.sh must create "$MODPATH/webroot"'
    )
    assert 'set_perm_recursive "$MODPATH" 0 0 0755 0644' in non_comment_lines, (
        'zygisk/module/customize.sh must keep recursive permissions 0755/0644'
    )
    assert 'extract "$ZIPFILE" "$file" "$MODPATH"' in non_comment_lines, (
        'zygisk/module/customize.sh must extract files via SHA-256 verified extract()'
    )

    for rel in EXPECTED_WEBROOT_FILES:
        mod_rel = f'webroot/{rel}'
        assert re.search(
            rf'(?<![A-Za-z0-9_./-]){re.escape(mod_rel)}(?![A-Za-z0-9_./-])',
            non_comment_lines,
        ), f'zygisk/module/customize.sh does not list {mod_rel} for extract'

    print('PASS webui packaging: webroot assets and customize.sh extraction parity verified')
    return True


def check_theming_and_accessibility() -> bool:
    """Verify Stock Universal Dynamic Theming v3.0.0 tokens, Monet bridge, and WCAG/a11y hooks."""
    index_html = (WEBROOT_DIR / 'index.html').read_text(encoding='utf-8')
    styles_css = (WEBROOT_DIR / 'styles.css').read_text(encoding='utf-8')
    theme_js = (WEBROOT_DIR / 'theme.js').read_text(encoding='utf-8')

    styles_lower = styles_css.lower()
    for token in (
        'data-theme="light"',
        'data-theme="dark"',
        'data-dynamic-color="true"',
        'data-dynamic-color="false"',
        'prefers-color-scheme: dark',
        'prefers-reduced-motion: reduce',
        '--surface',
        '--primary',
        'mui.kernelsu.org/internal/colors.css',
        'min-height: 44px',
        '44px',
    ):
        assert token in styles_css, f'styles.css missing required token: {token}'

    assert '--surfaceContainer' in styles_css, 'styles.css missing KernelSU --surfaceContainer bridge'

    for color_hex in ('#f6f8fc', '#1b1d24', '#2b5ac2', '#93b7ff'):
        assert color_hex in styles_lower, f'styles.css missing Cool-Slate/Periwinkle token: {color_hex}'

    for attr in (
        'data-theme-cycle',
        'data-theme-option="system"',
        'data-theme-option="light"',
        'data-theme-option="dark"',
        'data-dynamic-color-toggle',
        'role="switch"',
        '<dialog',
        'aria-current="page"',
    ):
        assert attr in index_html, f'index.html missing required control/a11y marker: {attr}'

    for token in (
        'prefers-color-scheme: dark',
        'data-theme',
        'data-effective-theme',
        'data-dynamic-color',
        'data-theme-cycle',
        'data-theme-option',
        'data-dynamic-color-toggle',
        '"system"',
        '"light"',
        '"dark"',
    ):
        assert token in theme_js, f'theme.js missing required controller token: {token}'

    print('PASS webui theming & a11y: Stock Universal Dynamic Theming v3.0.0 tokens verified')
    return True


def check_security_static_guards() -> bool:
    """Reject DOM HTML injection sinks and dynamic code evaluation in WebUI scripts."""
    forbidden = ('.innerHTML', 'eval(', 'new Function')
    for fname in ('app.js', 'theme.js'):
        src = (WEBROOT_DIR / fname).read_text(encoding='utf-8')
        for bad in forbidden:
            assert bad not in src, f'Security guard failed: {fname} must not use {bad}'

    print('PASS webui security: zero .innerHTML / eval( / new Function in JS sources')
    return True


def check_node_syntax_and_behavior() -> bool:
    """Run node --check and Node behavioral tests against app.js and theme.js when node exists."""
    node_bin = shutil.which('node')
    if not node_bin:
        print('SKIP webui node: node not found on PATH')
        return True

    for fname in ('theme.js', 'app.js'):
        res = subprocess.run(
            [node_bin, '--check', str(WEBROOT_DIR / fname)],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f'node --check failed for {fname}: {res.stderr}'

    with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR') or None) as td:
        harness = Path(td) / 'webui_test_harness.cjs'
        harness.write_text(NODE_HARNESS_JS, encoding='utf-8')
        res = subprocess.run(
            [
                node_bin,
                str(harness),
                str(WEBROOT_DIR / 'app.js'),
                str(WEBROOT_DIR / 'theme.js'),
            ],
            capture_output=True,
            text=True,
        )
        if res.stdout:
            print(res.stdout, end='')
        if res.stderr:
            print(res.stderr, end='', file=sys.stderr)
        assert res.returncode == 0, f'Node behavioral harness failed (exit {res.returncode})'

    print('PASS webui node: syntax check and behavioral unit tests verified')
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    check_packaging_and_extraction_parity()
    check_theming_and_accessibility()
    check_security_static_guards()
    check_node_syntax_and_behavior()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
