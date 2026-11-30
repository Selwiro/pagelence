package com.pagelence.core.content

import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.intOrNull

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

/**
 * Decode one versioned content file, requiring the version field to be present.
 *
 * Decoding first is not enough: the model's `schemaVersion` has a default of the
 * current version, so a file that lost the field silently passes the check.
 * The raw JSON is inspected first, and a missing field is reported by name.
 */
fun <T> decodeVersioned(
    label: String,
    text: String,
    expected: Int,
    deserializer: DeserializationStrategy<T>,
): T {
    val root = runCatching { PagelenceJson.parseToJsonElement(text) as? JsonObject }.getOrNull()
        ?: throw IllegalArgumentException("$label: not a JSON object")
    val declared = (root["schemaVersion"] as? JsonPrimitive)?.intOrNull
        ?: throw IllegalArgumentException("$label: schemaVersion is missing, this build reads $expected")
    requireContentVersion(label, declared, expected)
    return PagelenceJson.decodeFromString(deserializer, text)
}
