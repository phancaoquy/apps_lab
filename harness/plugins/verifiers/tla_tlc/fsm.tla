---- MODULE fsm ----
EXTENDS Integers, FiniteSets

CONSTANTS Tasks, MaxRetries

VARIABLES
    state, bugfix, hitl1, ready_to_fix, proved, hitl4, merged,
    unit_holds, merge_holds, tampered, ancestry_ok,
    ac_attempt, epoch_fails, unlock_count

vars == <<
    state, bugfix, hitl1, ready_to_fix, proved, hitl4, merged,
    unit_holds, merge_holds, tampered, ancestry_ok,
    ac_attempt, epoch_fails, unlock_count
>>

ActiveStates == {
    "INIT", "AADR01_WAIT_APPROVAL", "AADR02_DESIGN_GATE", "AADR03_DEP_GATE",
    "AADR04_DEBUG_GATE", "AADR04_EXEC_LOOP", "AADR05_KERNEL_PROOF",
    "AADR06_WAIT_REVIEW", "AADR08_MERGE_RELEASE", "AADR07_DEPLOY"
}
TerminalStates == {"DONE", "ABORTED"}
AllStates == ActiveStates \cup TerminalStates \cup {"CIRCUIT_OPEN", "TAMPER_ABORT"}

TypeOK ==
    /\ state \in [Tasks -> AllStates]
    /\ bugfix \in [Tasks -> BOOLEAN]
    /\ hitl1 \in [Tasks -> BOOLEAN]
    /\ ready_to_fix \in [Tasks -> BOOLEAN]
    /\ proved \in [Tasks -> BOOLEAN]
    /\ hitl4 \in [Tasks -> BOOLEAN]
    /\ merged \in [Tasks -> BOOLEAN]
    /\ unit_holds \in [Tasks -> BOOLEAN]
    /\ merge_holds \in [Tasks -> BOOLEAN]
    /\ tampered \in [Tasks -> BOOLEAN]
    /\ ancestry_ok \in [Tasks -> BOOLEAN]
    /\ ac_attempt \in [Tasks -> 0..4]
    /\ epoch_fails \in [Tasks -> 0..2]
    /\ unlock_count \in [Tasks -> 0..2]

Init ==
    /\ state = [t \in Tasks |-> "INIT"]
    /\ bugfix = [t \in Tasks |-> t = "t1"]
    /\ hitl1 = [t \in Tasks |-> FALSE]
    /\ ready_to_fix = [t \in Tasks |-> FALSE]
    /\ proved = [t \in Tasks |-> FALSE]
    /\ hitl4 = [t \in Tasks |-> FALSE]
    /\ merged = [t \in Tasks |-> FALSE]
    /\ unit_holds = [t \in Tasks |-> FALSE]
    /\ merge_holds = [t \in Tasks |-> FALSE]
    /\ tampered = [t \in Tasks |-> FALSE]
    /\ ancestry_ok = [t \in Tasks |-> TRUE]
    /\ ac_attempt = [t \in Tasks |-> 0]
    /\ epoch_fails = [t \in Tasks |-> 0]
    /\ unlock_count = [t \in Tasks |-> 0]

StartUnit(t) ==
    /\ state[t] = "INIT"
    /\ \A other \in Tasks : ~unit_holds[other]
    /\ unit_holds' = [unit_holds EXCEPT ![t] = TRUE]
    /\ state' = [state EXCEPT ![t] = "AADR01_WAIT_APPROVAL"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

ApproveHitl1(t) ==
    /\ state[t] = "AADR01_WAIT_APPROVAL"
    /\ hitl1' = [hitl1 EXCEPT ![t] = TRUE]
    /\ state' = [state EXCEPT ![t] = "AADR02_DESIGN_GATE"]
    /\ UNCHANGED <<bugfix, ready_to_fix, proved, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

DesignPass(t) ==
    /\ state[t] = "AADR02_DESIGN_GATE"
    /\ hitl1[t]
    /\ state' = [state EXCEPT ![t] = "AADR03_DEP_GATE"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

DepGateToExec(t) ==
    /\ state[t] = "AADR03_DEP_GATE"
    /\ ~bugfix[t]
    /\ state' = [state EXCEPT ![t] = "AADR04_EXEC_LOOP"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

DepGateToDebug(t) ==
    /\ state[t] = "AADR03_DEP_GATE"
    /\ bugfix[t]
    /\ state' = [state EXCEPT ![t] = "AADR04_DEBUG_GATE"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

DebugReady(t) ==
    /\ state[t] = "AADR04_DEBUG_GATE"
    /\ ready_to_fix' = [ready_to_fix EXCEPT ![t] = TRUE]
    /\ state' = [state EXCEPT ![t] = "AADR04_EXEC_LOOP"]
    /\ UNCHANGED <<bugfix, hitl1, proved, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

ExecRetry(t) ==
    /\ state[t] = "AADR04_EXEC_LOOP"
    /\ ac_attempt[t] < MaxRetries
    /\ ac_attempt' = [ac_attempt EXCEPT ![t] = @ + 1]
    /\ UNCHANGED <<state, bugfix, hitl1, ready_to_fix, proved, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, epoch_fails, unlock_count>>

ExecCircuit(t) ==
    /\ state[t] = "AADR04_EXEC_LOOP"
    /\ ac_attempt[t] = MaxRetries
    /\ state' = [state EXCEPT ![t] = "CIRCUIT_OPEN"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

ExecPass(t) ==
    /\ state[t] = "AADR04_EXEC_LOOP"
    /\ state' = [state EXCEPT ![t] = "AADR05_KERNEL_PROOF"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

KernelProved(t) ==
    /\ state[t] = "AADR05_KERNEL_PROOF"
    /\ proved' = [proved EXCEPT ![t] = TRUE]
    /\ state' = [state EXCEPT ![t] = "AADR06_WAIT_REVIEW"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

KernelBounce(t) ==
    /\ state[t] = "AADR05_KERNEL_PROOF"
    /\ epoch_fails[t] < MaxRetries
    /\ epoch_fails' = [epoch_fails EXCEPT ![t] = @ + 1]
    /\ proved' = [proved EXCEPT ![t] = FALSE]
    /\ ac_attempt' = [ac_attempt EXCEPT ![t] = 0]
    /\ state' = [state EXCEPT ![t] = "AADR04_EXEC_LOOP"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok, unlock_count>>

ApproveHitl4(t) ==
    /\ state[t] = "AADR06_WAIT_REVIEW"
    /\ proved[t]
    /\ \A other \in Tasks : ~merge_holds[other]
    /\ hitl4' = [hitl4 EXCEPT ![t] = TRUE]
    /\ merge_holds' = [merge_holds EXCEPT ![t] = TRUE]
    /\ state' = [state EXCEPT ![t] = "AADR08_MERGE_RELEASE"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, merged, unit_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

MergeReleasePass(t) ==
    /\ state[t] = "AADR08_MERGE_RELEASE"
    /\ hitl4[t]
    /\ merged' = [merged EXCEPT ![t] = TRUE]
    /\ merge_holds' = [merge_holds EXCEPT ![t] = FALSE]
    /\ state' = [state EXCEPT ![t] = "AADR07_DEPLOY"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, unit_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

DeployDone(t) ==
    /\ state[t] = "AADR07_DEPLOY"
    /\ merged[t]
    /\ unit_holds' = [unit_holds EXCEPT ![t] = FALSE]
    /\ state' = [state EXCEPT ![t] = "DONE"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, merge_holds, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

TamperDetect(t) ==
    /\ state[t] \in ActiveStates \cup {"CIRCUIT_OPEN"}
    /\ ~tampered[t]
    /\ tampered' = [tampered EXCEPT ![t] = TRUE]
    /\ merge_holds' = [merge_holds EXCEPT ![t] = FALSE]
    /\ state' = [state EXCEPT ![t] = "TAMPER_ABORT"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, unit_holds, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

CircuitUnlock(t) ==
    /\ state[t] = "CIRCUIT_OPEN"
    /\ ~tampered[t]
    /\ ~merged[t]
    /\ unlock_count[t] < 1
    /\ unlock_count' = [unlock_count EXCEPT ![t] = @ + 1]
    /\ ac_attempt' = [ac_attempt EXCEPT ![t] = 0]
    /\ epoch_fails' = [epoch_fails EXCEPT ![t] = 0]
    /\ state' = [state EXCEPT ![t] = "AADR04_EXEC_LOOP"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, unit_holds, merge_holds, tampered, ancestry_ok>>

AbortTask(t) ==
    /\ state[t] \in (ActiveStates \cup {"CIRCUIT_OPEN", "TAMPER_ABORT"})
    /\ unit_holds' = [unit_holds EXCEPT ![t] = FALSE]
    /\ merge_holds' = [merge_holds EXCEPT ![t] = FALSE]
    /\ state' = [state EXCEPT ![t] = "ABORTED"]
    /\ UNCHANGED <<bugfix, hitl1, ready_to_fix, proved, hitl4, merged, tampered, ancestry_ok, ac_attempt, epoch_fails, unlock_count>>

DoneStutter ==
    /\ \A t \in Tasks : state[t] \in TerminalStates
    /\ UNCHANGED vars

StepTask(t) ==
    \/ StartUnit(t)
    \/ ApproveHitl1(t)
    \/ DesignPass(t)
    \/ DepGateToExec(t)
    \/ DepGateToDebug(t)
    \/ DebugReady(t)
    \/ ExecRetry(t)
    \/ ExecCircuit(t)
    \/ ExecPass(t)
    \/ KernelProved(t)
    \/ KernelBounce(t)
    \/ ApproveHitl4(t)
    \/ MergeReleasePass(t)
    \/ DeployDone(t)
    \/ TamperDetect(t)
    \/ CircuitUnlock(t)
    \/ AbortTask(t)

Next == (\E t \in Tasks : StepTask(t)) \/ DoneStutter

Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

Inv_ScopeLockMutualExclusion ==
    /\ Cardinality({t \in Tasks : unit_holds[t]}) <= 1
    /\ Cardinality({t \in Tasks : merge_holds[t]}) <= 1
    /\ \A t \in Tasks : state[t] \in TerminalStates => (~unit_holds[t] /\ ~merge_holds[t])

Inv_ZeroBypassToDeploy ==
    \A t \in Tasks :
        state[t] \in {"AADR07_DEPLOY", "DONE"} =>
            (hitl1[t] /\ (~bugfix[t] \/ ready_to_fix[t]) /\ proved[t] /\ hitl4[t] /\ merged[t])

Inv_TamperContainment ==
    \A t \in Tasks :
        tampered[t] => (state[t] \in {"TAMPER_ABORT", "ABORTED"} /\ ~merge_holds[t])

Inv_MainCleanPreHitl4 ==
    \A t \in Tasks : ~hitl4[t] => ~merged[t]

MaxAttemptInvariant ==
    \A t \in Tasks : ac_attempt[t] <= MaxRetries /\ epoch_fails[t] <= MaxRetries /\ unlock_count[t] <= 2

Liveness_BoundedTermination == <>(\A t \in Tasks : state[t] \in TerminalStates)
====
