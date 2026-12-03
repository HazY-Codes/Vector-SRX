#!/usr/bin/env python3
"""Host regression tests for Samsung One UI android.uid.system legacy-hook bypass and log suppression."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def extract_method_block(source: str, signature_marker: str) -> str:
    start = source.index(signature_marker)
    # Walk back to start of line / annotations
    line_start = source.rfind('\n', 0, start) + 1
    brace_open = source.index('{', start)
    depth = 0
    for idx in range(brace_open, len(source)):
        ch = source[idx]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return source[line_start:idx + 1]
    raise RuntimeError(f'Unbalanced braces for {signature_marker}')


STUBS = {
    'android/content/pm/PackageManager.java': """
package android.content.pm;
public class PackageManager {
    public static class NameNotFoundException extends Exception {
        public NameNotFoundException() { super(); }
        public NameNotFoundException(String name) { super(name); }
    }
}
""",
    'android/util/Log.java': """
package android.util;
import java.util.ArrayList;
import java.util.List;
public class Log {
    public static final List<String> ERRORS = new ArrayList<>();
    public static int i(String tag, String msg) { return 0; }
    public static int w(String tag, String msg) { return 0; }
    public static int e(String tag, String msg) { ERRORS.add(msg); return 0; }
    public static int e(String tag, String msg, Throwable t) { ERRORS.add(msg); return 0; }
}
""",
    'org/matrix/vector/util/Log.java': """
package org.matrix.vector.util;
public class Log {
    public static String getStackTraceString(Throwable tr) {
        return tr == null ? "null" : tr.getClass().getName() + ": " + tr.getMessage();
    }
}
""",
    'org/matrix/vector/impl/di/OriginalInvoker.java': """
package org.matrix.vector.impl.di;
public interface OriginalInvoker {
    Object invoke() throws Throwable;
}
""",
    'org/matrix/vector/impl/hooks/VectorLegacyCallback.java': """
package org.matrix.vector.impl.hooks;
import java.lang.reflect.Executable;
public class VectorLegacyCallback<T extends Executable> {
    private final T method;
    private Object thisObject;
    private Object[] args;
    private Object result;
    private Throwable throwable;
    private boolean skipped;
    public VectorLegacyCallback(T method, Object thisObject, Object[] args) {
        this.method = method;
        this.thisObject = thisObject;
        this.args = args;
    }
    public T getMethod() { return method; }
    public Object getThisObject() { return thisObject; }
    public void setThisObject(Object v) { this.thisObject = v; }
    public Object[] getArgs() { return args; }
    public void setArgs(Object[] v) { this.args = v; }
    public boolean isSkipped() { return skipped; }
    public Object getResult() { return result; }
    public void setResult(Object r) { this.result = r; this.throwable = null; this.skipped = true; }
    public Throwable getThrowable() { return throwable; }
    public void setThrowable(Throwable t) { this.throwable = t; this.result = null; this.skipped = true; }
}
""",
}

FIXTURE_TEMPLATE = """
package org.matrix.vector.legacy;

import android.util.Log;
import java.lang.reflect.Executable;
import org.matrix.vector.impl.di.OriginalInvoker;
import org.matrix.vector.impl.hooks.VectorLegacyCallback;

public class LegacyProductionFixture {
    public interface HookObserver {
        void onBefore(VectorLegacyCallback<Executable> cb);
        void onAfter(VectorLegacyCallback<Executable> cb);
    }

    public static final class XposedBridge {
        public static final String TAG = "Vector-Bridge";

        public static final class LegacyApiSupport<T extends Executable> {
            private final VectorLegacyCallback<T> callback;
            private final Object[] legacyHooks;
            public LegacyApiSupport(VectorLegacyCallback<T> callback, Object[] legacyHooks) {
                this.callback = callback;
                this.legacyHooks = legacyHooks;
            }
            @SuppressWarnings("unchecked")
            public void handleBefore() {
                if (legacyHooks != null) {
                    for (Object h : legacyHooks) {
                        ((HookObserver) h).onBefore((VectorLegacyCallback<Executable>) callback);
                    }
                }
            }
            @SuppressWarnings("unchecked")
            public void handleAfter() {
                if (legacyHooks != null) {
                    for (Object h : legacyHooks) {
                        ((HookObserver) h).onAfter((VectorLegacyCallback<Executable>) callback);
                    }
                }
            }
        }

        // PRODUCTION_XPOSED_BRIDGE_LOG
    }

    // PRODUCTION_PROCESS_LEGACY_HOOK

    // PRODUCTION_SNEAKY_THROW
}
"""

TEST_JAVA = """
import android.content.pm.PackageManager;
import android.util.Log;
import java.lang.reflect.Method;
import java.util.concurrent.atomic.AtomicInteger;
import org.matrix.vector.legacy.LegacyProductionFixture;

public class LegacySharedUidTest {
    static class DummyPm {
        public Object getApplicationInfoAsUser(String pkg, int flags, int userId) {
            return pkg;
        }
        public Object getPackageInfoAsUser(String pkg, int flags, int userId) {
            return pkg;
        }
    }

    public static void main(String[] args) throws Exception {
        LegacyProductionFixture delegate = new LegacyProductionFixture();
        Method getAppInfo = DummyPm.class.getDeclaredMethod("getApplicationInfoAsUser", String.class, int.class, int.class);
        Method getPkgInfo = DummyPm.class.getDeclaredMethod("getPackageInfoAsUser", String.class, int.class, int.class);

        AtomicInteger hookCalls = new AtomicInteger();
        LegacyProductionFixture.HookObserver hook = new LegacyProductionFixture.HookObserver() {
            @Override
            public void onBefore(org.matrix.vector.impl.hooks.VectorLegacyCallback<java.lang.reflect.Executable> cb) {
                hookCalls.incrementAndGet();
            }
            @Override
            public void onAfter(org.matrix.vector.impl.hooks.VectorLegacyCallback<java.lang.reflect.Executable> cb) {
                hookCalls.incrementAndGet();
            }
        };
        Object[] hooks = new Object[] { hook };
        DummyPm receiver = new DummyPm();

        // 1. Exact Samsung shared-UID probe ("android.uid.system") bypasses hooks and rethrows checked NameNotFoundException via sneakyThrow.
        boolean threwNotFound = false;
        try {
            delegate.processLegacyHook(
                getAppInfo,
                receiver,
                new Object[] { "android.uid.system", 0, 0 },
                hooks,
                () -> { throw new PackageManager.NameNotFoundException("android.uid.system"); }
            );
        } catch (Throwable t) {
            threwNotFound = (t instanceof PackageManager.NameNotFoundException)
                && "android.uid.system".equals(t.getMessage());
        }
        assert threwNotFound : "Expected NameNotFoundException to propagate from original invoker";
        assert hookCalls.get() == 0 : "Legacy callbacks must NOT run for getApplicationInfoAsUser(android.uid.system)";

        // 2. Ordinary package lookup on getApplicationInfoAsUser MUST invoke before + after hooks.
        Object res = delegate.processLegacyHook(
            getAppInfo,
            receiver,
            new Object[] { "com.samsung.android.dialer", 0, 0 },
            hooks,
            () -> "ok-dialer"
        );
        assert "ok-dialer".equals(res);
        assert hookCalls.get() == 2 : "Expected before+after callbacks for normal package, got " + hookCalls.get();

        // 3. Different method name with "android.uid.system" MUST still invoke before + after hooks.
        hookCalls.set(0);
        Object pkgRes = delegate.processLegacyHook(
            getPkgInfo,
            receiver,
            new Object[] { "android.uid.system", 0, 0 },
            hooks,
            () -> "ok-pkginfo"
        );
        assert "ok-pkginfo".equals(pkgRes);
        assert hookCalls.get() == 2 : "Expected before+after callbacks for non-getApplicationInfoAsUser";

        // 4. Empty and null args must not throw NPE/AIOOBE and must dispatch normally.
        hookCalls.set(0);
        delegate.processLegacyHook(getAppInfo, receiver, new Object[0], hooks, () -> "empty");
        delegate.processLegacyHook(getAppInfo, receiver, null, hooks, () -> "null-args");
        assert hookCalls.get() == 4;
        System.out.println("PASS LegacyDelegateImpl: android.uid.system bypasses hooks while normal lookups dispatch");

        // 5. XposedBridge.log(Throwable) suppresses ONLY PackageManager$NameNotFoundException("android.uid.system").
        Log.ERRORS.clear();
        LegacyProductionFixture.XposedBridge.log(new PackageManager.NameNotFoundException("android.uid.system"));
        assert Log.ERRORS.isEmpty() : "Expected NameNotFoundException(android.uid.system) to be suppressed";

        LegacyProductionFixture.XposedBridge.log(new PackageManager.NameNotFoundException("com.other.missing"));
        assert Log.ERRORS.size() == 1 : "Other NameNotFoundException messages must still be logged";

        LegacyProductionFixture.XposedBridge.log(new RuntimeException("android.uid.system"));
        assert Log.ERRORS.size() == 2 : "Non-NameNotFoundException with android.uid.system must still be logged";

        LegacyProductionFixture.XposedBridge.log((Throwable) null);
        assert Log.ERRORS.size() == 3 : "Null throwable must still be logged";
        System.out.println("PASS XposedBridge.log: targeted NameNotFoundException(android.uid.system) suppression verified");
    }
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jdk', type=Path, help='JDK home directory')
    parser.add_argument('--sdk', type=Path, help='Android SDK directory')
    parser.add_argument('--output', type=Path, default=ROOT / 'build/legacy-tests')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)

    jdk = args.jdk or (Path(os.environ['JAVA_HOME']) if 'JAVA_HOME' in os.environ else None)
    if not jdk:
        java_bin = shutil.which('java')
        if java_bin:
            jdk = Path(java_bin).resolve().parents[1]
    sdk = args.sdk or (Path(os.environ['ANDROID_HOME']) if 'ANDROID_HOME' in os.environ else Path.home() / 'android-sdk')
    if not jdk or not sdk.exists():
        raise RuntimeError('JDK and Android SDK are required')

    android_jar = sorted(
        (sdk / 'platforms').glob('android-*/android.jar'),
        key=lambda p: int(p.parent.name.split('-', 1)[1]) if p.parent.name.split('-', 1)[1].isdigit() else 0,
    )[-1]
    stub_src = out / 'stubs'
    classes = out / 'classes'
    classes.mkdir(parents=True, exist_ok=True)

    stub_files = []
    for rel, content in STUBS.items():
        p = stub_src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content.strip() + '\n')
        stub_files.append(p)

    delegate_src = (ROOT / 'legacy/src/main/java/org/matrix/vector/legacy/LegacyDelegateImpl.java').read_text()
    bridge_src = (ROOT / 'legacy/src/main/java/de/robv/android/xposed/XposedBridge.java').read_text()

    process_hook_method = extract_method_block(delegate_src, 'public Object processLegacyHook(')
    sneaky_throw_method = extract_method_block(delegate_src, 'private static <T extends Throwable> void sneakyThrow(')
    bridge_log_method = extract_method_block(bridge_src, 'public synchronized static void log(Throwable t)')

    fixture_file = stub_src / 'org/matrix/vector/legacy/LegacyProductionFixture.java'
    fixture_file.parent.mkdir(parents=True, exist_ok=True)
    fixture_file.write_text(
        FIXTURE_TEMPLATE
        .replace('// PRODUCTION_XPOSED_BRIDGE_LOG', bridge_log_method)
        .replace('// PRODUCTION_PROCESS_LEGACY_HOOK', process_hook_method)
        .replace('// PRODUCTION_SNEAKY_THROW', sneaky_throw_method)
        .strip() + '\n'
    )
    stub_files.append(fixture_file)

    test_file = out / 'LegacySharedUidTest.java'
    test_file.write_text(TEST_JAVA.strip() + '\n')

    subprocess.run([
        str(jdk / 'bin/javac'),
        '-cp', str(android_jar),
        '-d', str(classes),
        *map(str, stub_files),
        str(test_file),
    ], check=True)

    cp = f'{classes}{os.pathsep}{android_jar}'
    subprocess.run([str(jdk / 'bin/java'), '-ea', '-cp', cp, 'LegacySharedUidTest'], check=True)


if __name__ == '__main__':
    main()
