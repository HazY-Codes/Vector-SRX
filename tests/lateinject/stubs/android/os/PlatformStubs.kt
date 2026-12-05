// Host-test stubs for android.os referenced by Main.kt.
package android.os

interface IBinder

object Process {
    fun myUid(): Int = 1000
}
