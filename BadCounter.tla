---- MODULE BadCounter ----
EXTENDS Naturals

VARIABLE count

Init == count = 0

Next == count' = count + 1

Spec == Init /\ [][Next]_count

TypeInvariant == count \in 0..3

====
