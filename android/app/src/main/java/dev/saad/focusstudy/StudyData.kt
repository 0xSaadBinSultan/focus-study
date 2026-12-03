package dev.saad.focusstudy

import org.json.JSONObject
import java.time.LocalDate
import java.time.ZoneId
import java.util.Locale

data class Topic(val id: String, val name: String, val goalMinutes: Double, val status: String, val notes: String, val seconds: Map<String, Double>)
data class ActivityRow(val topicId: String, val started: Long, val seconds: Double, val reason: String, val legacy: Boolean)
data class StudyData(val generated: Long, val zone: ZoneId, val today: LocalDate, val topics: List<Topic>, val totals: Map<String, Double>, val completed: Map<String, Int>, val daily: Map<LocalDate, Double>, val recent: List<ActivityRow>) {
    companion object {
        val periods = listOf("1", "7", "30", "all")

        private fun number(value: JSONObject, key: String): Double {
            val result = value.getDouble(key)
            require(result.isFinite() && result >= 0 && result <= 3_153_600_000.0) { "Invalid study duration." }
            return result
        }

        fun parse(text: String): StudyData {
            val root = JSONObject(text)
            require(root.getInt("schema_version") == 1) { "This snapshot format is not supported. Update Focus Study." }
            require(root.getBoolean("view_only")) { "Choose a Focus Study viewing snapshot." }
            val generated = root.getDouble("generated")
            require(generated.isFinite() && generated > 0 && generated < 4_102_444_800.0) { "Invalid snapshot date." }
            val zone = ZoneId.of(root.getString("timezone"))
            val today = LocalDate.parse(root.getString("today"))
            val totals = periods.associateWith { number(root.getJSONObject("totals"), it) }
            val completed = periods.associateWith {
                val count = root.getJSONObject("completed").getInt(it)
                require(count in 0..1_000_000) { "Invalid session count." }; count
            }
            val array = root.getJSONArray("topics")
            require(array.length() <= 10000) { "This snapshot contains too many topics." }
            val topics = (0 until array.length()).map { index ->
                val item = array.getJSONObject(index)
                val id = item.getString("id"); val name = item.getString("name")
                require(id.isNotBlank() && id.length <= 128 && name.isNotBlank() && name.length <= 100) { "Invalid topic." }
                val goal = number(item, "goal_minutes")
                require(goal <= 600000) { "Invalid topic goal." }
                val status = item.getString("status")
                require(status in setOf("ongoing", "completed", "archived")) { "Invalid topic status." }
                val notes = item.optString("notes").take(10000)
                Topic(id, name, goal, status, notes, periods.associateWith { number(item.getJSONObject("seconds"), it) })
            }
            require(topics.map { it.id }.distinct().size == topics.size) { "Duplicate topics in snapshot." }
            val days = root.getJSONObject("daily")
            require(days.length() <= 1000) { "Too many daily records." }
            val daily = days.keys().asSequence().associate { LocalDate.parse(it) to number(days, it) }
            val rows = root.getJSONArray("recent")
            val recent = (0 until minOf(rows.length(), 200)).map { index ->
                val item = rows.getJSONObject(index)
                val started = item.getDouble("started")
                require(started.isFinite() && started > 0 && started < 4_102_444_800.0) { "Invalid activity date." }
                ActivityRow(item.getString("topic_id"), (started * 1000).toLong(), number(item, "seconds"), item.getString("reason").take(100), item.getBoolean("legacy"))
            }
            return StudyData((generated * 1000).toLong(), zone, today, topics, totals, completed, daily, recent)
        }
    }
}

fun duration(seconds: Double): String {
    val value = seconds.coerceAtLeast(0.0).toLong()
    val hours = value / 3600; val minutes = value % 3600 / 60; val remainder = value % 60
    return if (hours > 0) String.format(Locale.getDefault(), "%dh %02dm", hours, minutes)
    else String.format(Locale.getDefault(), "%dm %02ds", minutes, remainder)
}
