---- MODULE Counter ----
\* Bug: the counter is supposed to wrap at 5, but it wraps at 6.
EXTENDS Naturals

VARIABLE
    \* @type: Int;  (type annotation for Apalache; a comment to TLC)
    x

Init == x = 0
Next == x' = (x + 1) % 6

Spec == Init /\ [][Next]_x

TypeOK == x \in 0..4
====
