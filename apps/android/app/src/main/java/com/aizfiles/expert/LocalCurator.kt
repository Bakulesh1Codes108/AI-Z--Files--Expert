package com.aizfiles.expert

import androidx.documentfile.provider.DocumentFile

data class CuratedEntry(
    val name: String,
    val sizeBytes: Long,
    val category: String,
    val topic: String,
    val nsfwLocked: Boolean,
    val securityFlag: String
)

/**
 * Offline-first local file classifier, NSFW guard, and static spoof checker for Android SAF trees.
 * Mirrors the Python core (`aifm/`) with zero network permissions.
 */
object LocalCurator {
    private val nsfwKeywords = listOf("nsfw", "xxx", "porn", "erotic", "nudity", "explicit_adult")
    private val execExts = setOf("exe", "sh", "bat", "apk", "dex", "so", "bin")
    private val safeExts = setOf("jpg", "jpeg", "png", "gif", "webp", "heic", "mp4", "mov", "pdf", "txt", "md", "zip")

    private val topicRules = mapOf(
        "Aquarium-Shrimp" to listOf("shrimp", "fish", "aquarium", "tank", "moss", "betta"),
        "Family" to listOf("family", "birthday", "wedding", "mom", "dad", "kids", "vacation"),
        "Finance-Receipts" to listOf("invoice", "receipt", "tax", "bank", "budget"),
        "Documents" to listOf("pdf", "docx", "notes", "report")
    )

    fun inspectFolder(root: DocumentFile, learnedMap: Map<String, String> = emptyMap()): List<CuratedEntry> {
        val out = mutableListOf<CuratedEntry>()
        for (doc in root.listFiles()) {
            val name = doc.name ?: continue
            if (doc.isDirectory) continue
            val lower = name.lowercase()
            val nsfw = nsfwKeywords.any { lower.contains(it) }
            val parts = lower.split('.')
            val ext = parts.lastOrNull() ?: ""
            val doubleExt = parts.size >= 3 && execExts.contains(ext) && safeExts.contains(parts[parts.size - 2])
            val secFlag = if (doubleExt) "HIGH:double_extension" else "none"

            val category = when (ext) {
                "jpg", "jpeg", "png", "gif", "webp", "heic" -> "images"
                "mp4", "mov", "mkv", "avi", "webm" -> "audio_video"
                "pdf", "doc", "docx", "txt", "md" -> "docs"
                "zip", "tar", "gz", "7z" -> "archives"
                else -> "unknown"
            }

            val learnedTopic = learnedMap.entries.firstOrNull { lower.contains(it.key) }?.value
            val topic = learnedTopic ?: topicRules.entries.firstOrNull { (_, kws) ->
                kws.any { lower.contains(it) }
            }?.key ?: category.replaceFirstChar { it.uppercase() }

            out.add(
                CuratedEntry(
                    name = if (nsfw) "<NSFW-LOCKED>" else name,
                    sizeBytes = doc.length(),
                    category = category,
                    topic = if (nsfw) "Vault-NSFW" else topic,
                    nsfwLocked = nsfw,
                    securityFlag = secFlag
                )
            )
        }
        return out
    }
}
