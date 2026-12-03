package dev.saad.focusstudy

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class StudyDataTest {
    private fun fixture() = javaClass.getResource("/snapshot.json")!!.readText()

    @Test fun parsesTheDesktopSnapshotAndKeepsPeriodTotals() {
        val data = StudyData.parse(fixture())
        assertEquals(1200.0, data.totals.getValue("all"), 0.0001)
        assertEquals(1200.0, data.totals.getValue("1"), 0.0001)
        assertEquals(1, data.completed.getValue("all"))
        val topic = data.topics.first { it.name == "Probability" }
        assertEquals(120.0, topic.goalMinutes, 0.0001)
        assertEquals(1200.0, topic.seconds.getValue("all"), 0.0001)
    }

    @Test fun rejectsUnknownSchemaVersions() {
        val json = JSONObject(fixture()).put("schema_version", 2)
        assertThrows(IllegalArgumentException::class.java) { StudyData.parse(json.toString()) }
    }

    @Test fun rejectsNegativeDurationsWithoutReplacingGoodData() {
        val json = JSONObject(fixture())
        json.getJSONObject("totals").put("all", -1)
        assertThrows(IllegalArgumentException::class.java) { StudyData.parse(json.toString()) }
    }

    @Test fun rejectsDuplicateTopicIdentities() {
        val json = JSONObject(fixture())
        val topics = json.getJSONArray("topics")
        topics.put(topics.getJSONObject(0))
        assertThrows(IllegalArgumentException::class.java) { StudyData.parse(json.toString()) }
    }

    @Test fun formatsTimeWithoutConfusingHoursAndMinutes() {
        assertEquals("1h 30m", duration(5400.0))
        assertEquals("20m 00s", duration(1200.0))
        assertEquals("0m 00s", duration(0.0))
    }
}
