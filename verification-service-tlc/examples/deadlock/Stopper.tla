---- MODULE Stopper ----
\* Counts up to 3 and then has no enabled action: a deadlock.
EXTENDS Naturals

VARIABLE x

Init == x = 0
Next == x < 3 /\ x' = x + 1

Spec == Init /\ [][Next]_x
====
