// Host-test stub for android.content.pm.ActivityInfo referenced by ParasiticManagerSystemHooker.kt.
package android.content.pm

class ActivityInfo() {
    var packageName: String = ""
    var processName: String = ""
    var theme: Int = 0
    var flags: Int = 0

    constructor(orig: ActivityInfo) : this() {
        packageName = orig.packageName
        processName = orig.processName
        theme = orig.theme
        flags = orig.flags
    }

    companion object {
        const val FLAG_EXCLUDE_FROM_RECENTS = 0x00800000
        const val FLAG_FINISH_ON_CLOSE_SYSTEM_DIALOGS = 0x00000004
    }
}
