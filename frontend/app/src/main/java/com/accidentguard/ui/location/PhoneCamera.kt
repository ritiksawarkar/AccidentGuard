package com.accidentguard.ui.location

/** Only the first phone fix and explicit recenter choose a zoom. Fitting is always manual. */
internal class PhoneCamera {
    enum class Move { NONE, CENTER, STREET }
    private var centered = false

    fun follow(width: Int, height: Int, hasFix: Boolean, exploring: Boolean, recenter: Boolean): Move {
        if (width <= 0 || height <= 0 || !hasFix || exploring && !recenter) return Move.NONE
        val street = !centered || recenter
        centered = true
        return if (street) Move.STREET else Move.CENTER
    }
}
