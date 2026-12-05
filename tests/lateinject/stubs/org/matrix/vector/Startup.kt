// Host-test stub for org.matrix.vector.Startup referenced by Main.kt.
package org.matrix.vector

import org.matrix.vector.ipc.IFrameworkService

object Startup {
    fun initXposed(isSystem: Boolean, processName: String?, appDir: String?, service: IFrameworkService?) {}
    fun bootstrapXposed(isSystemAndLateInject: Boolean) {}
}
