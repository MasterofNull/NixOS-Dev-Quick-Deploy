-------------------------- MODULE AQHaltAndLease --------------------------
EXTENDS Naturals
CONSTANTS MaxEpoch, LeaseIds
VARIABLES halted, epoch, leases

Init ==
    /\ halted = FALSE
    /\ epoch = 0
    /\ leases = {}

MintLease ==
    /\ ~halted
    /\ \E id \in LeaseIds \ leases: leases' = leases \cup {id}
    /\ UNCHANGED <<halted, epoch>>

RevokeEpoch ==
    /\ epoch < MaxEpoch
    /\ epoch' = epoch + 1
    /\ leases' = {}
    /\ UNCHANGED halted

TriggerHalt ==
    /\ ~halted
    /\ halted' = TRUE
    /\ leases' = {}
    /\ UNCHANGED epoch

ClearHalt ==
    /\ halted
    /\ halted' = FALSE
    /\ UNCHANGED <<epoch, leases>>

Next == MintLease \/ RevokeEpoch \/ TriggerHalt \/ ClearHalt

TypeInvariant ==
    /\ halted \in BOOLEAN
    /\ epoch \in 0..MaxEpoch
    /\ leases \subseteq LeaseIds

HaltSafetyInvariant == halted => leases = {}
=============================================================================
