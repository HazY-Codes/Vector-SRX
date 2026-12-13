// Host-test stub for android.content.Intent referenced by ParasiticManagerSystemHooker.kt.
package android.content

class Intent {
    private val categories = mutableSetOf<String>()

    fun addCategory(category: String): Intent = apply {
        categories.add(category)
    }

    fun hasCategory(category: String): Boolean = categories.contains(category)
}
