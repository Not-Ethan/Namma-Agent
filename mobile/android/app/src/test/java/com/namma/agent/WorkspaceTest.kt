package com.namma.agent

import com.namma.agent.data.SubRun
import com.namma.agent.data.collectChatFiles
import com.namma.agent.data.currentPromptRuns
import com.namma.agent.data.promptGroups
import com.namma.agent.data.promptLabel
import com.namma.agent.ui.chat.Msg
import com.namma.agent.ui.chat.Todo
import org.junit.Assert.assertEquals
import org.junit.Test

/** The workspace sheet's data: the desktop side pane's grouping, on the phone. */
class WorkspaceTest {
    private fun run(id: String, prompt: String?, status: String = "completed") =
        SubRun(id, null, "delegate", id, "", "", status, 0, "", 1, "", "", "", emptyList(), id, 0, null, promptTurnId = prompt)

    private val messages = listOf(
        Msg("u1", "user", "Compare two phones", dbId = "10"),
        Msg("a1", "assistant", "Here's a chart ![c](/api/media/charts/c1.png).", dbId = "11",
            plan = listOf(Todo("Find specs", "completed"))),
        Msg("u2", "user", "I attached a file saved at /tmp/x/notes.txt (notes.txt). Use read_document on it, then: summarise", dbId = "12"),
        Msg("a2", "assistant", "Done, see /api/media/docs/summary.md.", dbId = "13"),
    )

    @Test fun filesComeFromAttachmentsAndGeneratedMedia() {
        val files = collectChatFiles(messages)
        assertEquals(listOf("c1.png", "notes.txt", "summary.md"), files.map { it.name })
        assertEquals(listOf("image", "text", "text"), files.map { it.kind })
        assertEquals(listOf("generated", "attachment", "generated"), files.map { it.source })
    }

    @Test fun everythingGroupsUnderItsPromptNewestFirst() {
        val runs = listOf(run("r1", "10"), run("r2", "12", "running"), run("r3", "99"))
        val groups = promptGroups(messages, runs, todos = listOf(Todo("Read notes", "in_progress")), todosFor = "12", files = collectChatFiles(messages))
        assertEquals(listOf("12", "10", "earlier"), groups.map { it.key })
        assertEquals(listOf("r2"), groups[0].runs.map { it.id })
        assertEquals(listOf("Read notes"), groups[0].plan.map { it.text })          // the live plan
        assertEquals(listOf("Find specs"), groups[1].plan.map { it.text })          // the saved plan
        assertEquals(listOf("notes.txt", "summary.md"), groups[0].files.map { it.name })
        assertEquals(listOf("r3"), groups[2].runs.map { it.id })                     // its prompt isn't here
    }

    @Test fun theDockShowsOnlyTheCurrentPromptsRuns() {
        val runs = listOf(run("old", "10"), run("now", "12"), run("untagged-live", null, "running"), run("untagged-done", null))
        assertEquals(listOf("now", "untagged-live"), currentPromptRuns(runs, messages).map { it.id })
    }

    @Test fun promptHeadersReadPlainly() {
        assertEquals("📎 notes.txt Use read_document on it, then: summarise", promptLabel(messages[2].text))
    }
}
