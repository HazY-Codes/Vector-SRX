// Host-test stubs for org.matrix.vector.ipc referenced by Main.kt.
package org.matrix.vector.ipc

import android.os.IBinder

interface IFrameworkService {
    companion object Stub {
        fun asInterface(binder: IBinder): IFrameworkService =
            object : IFrameworkService {}
    }
}
