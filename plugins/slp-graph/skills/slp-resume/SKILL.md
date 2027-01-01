---
name: slp-resume
description: Seamlessly resume an active SLP Graph assignment in a new conversation or after switching Antigravity accounts without depending on prior chat sessions. Use for /slp-resume or when picking up interrupted multi-agent work.
---

# Resume SLP Graph Assignment (Multi-Account Safe)

Because `slp-graph_desk` stores all state in a local SQLite database under the OS profile, any new conversation on any Antigravity account can take over an active assignment with zero dependency on the previous conversation.

## Steps

1. **Discover assignments:** If `assignment_id` is not provided, call `slp_assignment_list` (optionally filtered by `workspace_path`) and select the target assignment.
2. **Claim ownership & load continuity packet:** Call `slp_handoff_resume` with:
   - `action: "resume"`
   - `assignment_id: "<id>"`
   - `new_owner_role: "lead"` (or `"supervisor"`)
   - `reason: "account_switch_or_new_session"`
3. **Reconcile live state from the packet:**
   - **Stale `in_progress` tasks:** Check actual working tree/git diff first; prior subagents may have stopped on account switch. Decide whether to inspect partial edits, record observations, or re-dispatch cleanly.
   - **Pending `handed_back` tasks:** Run real verification commands, log `slp_observation_record`, and settle via `slp_task_settle`.
   - **Stale/pending/findings reviews:** Re-run `slp-reviewer` on the current pinned candidate where reviews are `is_stale` or `PENDING`.
   - **Open graph contradictions:** Inspect active `contradicts` edges before dispatching dependent work.
   - **Linked Swarm runs:** If the assignment has an active `swarm:*` `Run` node, call `slp_swarm_sync(action="status", assignment_id="<id>")` and run `action="import_board"` if `board_head > last_imported_seq`.
4. **Refresh UI (optional):** Call `slp_open_desk(assignment_id="<id>")` so the Human sees the resumed owner and live status.
5. **Continue execution:** Follow `recommended_next_actions` from the continuity packet or confirm the next step with the Human if ambiguity exists.
