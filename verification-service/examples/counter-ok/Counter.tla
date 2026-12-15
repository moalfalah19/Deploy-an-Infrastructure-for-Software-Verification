---- MODULE Counter ----
EXTENDS Naturals

VARIABLE
    \* @type: Int;  (type annotation for Apalache; a comment to TLC)
    x

Init == x = 0
Next == x' = (x + 1) % 5

Spec == Init /\ [][Next]_x

TypeOK == x \in 0..4
====
