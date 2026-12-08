// Host-test stub for org.matrix.vector.service.BridgeService referenced by ParasiticManagerSystemHooker.kt.
package org.matrix.vector.service

import org.matrix.vector.ipc.IVectorDaemon

object BridgeService {
    object DefaultDaemon : IVectorDaemon {
        @Volatile var preStartCalls: Int = 0

        override fun preStartManager(): Boolean {
            preStartCalls++
            return true
        }
    }

    @Volatile private var currentService: IVectorDaemon? = DefaultDaemon

    @JvmStatic
    fun getService(): IVectorDaemon? = currentService
}
