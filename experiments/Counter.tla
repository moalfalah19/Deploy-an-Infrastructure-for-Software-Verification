---- MODULE Counter ----
EXTENDS Naturals

VARIABLE count

Init == count = 0

Next == 
    \/ (count < 3 /\ count' = count + 1)
    \/ (count = 3 /\ count' = 0)

Spec == Init /\ [][Next]_count

TypeInvariant == count \in 0..3

====

