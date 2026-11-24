package com.pagelence.core.content

/**
 * One gate for the declared format version of a shipped content file.
 *
 * Every reader used to decode its file and trust it: a `schemaVersion` written
 * for another build still produced a readable object, and the mismatch only
 * showed up as missing or wrong data. Readers now call this after decoding, so
 * an older file fails loudly instead of being half-understood.
 *
 * @param label package-relative path, quoted back in the failure message.
 * @param actual `schemaVersion` the file declares.
 * @param expected the only version this build understands.
 * @throws IllegalArgumentException when the file is not the expected format.
 */
fun requireContentVersion(label: String, actual: Int, expected: Int) {
    require(actual == expected) {
        "$label: schemaVersion $actual, this build reads $expected"
    }
}
