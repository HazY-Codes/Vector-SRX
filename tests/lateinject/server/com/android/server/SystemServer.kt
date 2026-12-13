// Isolated server-class fixture compiled outside the main classpath to verify
// ClassLoader-specific resolution and fallback behavior.
package com.android.server

import android.os.IBinder

class SystemServer {
    fun startBootstrapServices() {}
}

class TestActivityBinder : IBinder
