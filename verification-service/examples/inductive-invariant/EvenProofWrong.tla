---- MODULE EvenProofWrong ----
\* A proof that fails on purpose. NotSeven ("x is not 7") is true in every
\* reachable state, but it is not inductive: from x = 5, one step leads to 7.
\* TLAPS can't prove step <1>2, the same step Apalache finds a counterexample for.
EXTENDS Even, TLAPS

Spec == Init /\ [][Next]_x

THEOREM SafeTheorem == Spec => []NotSeven
<1>1. Init => NotSeven
  BY DEF Init, NotSeven
<1>2. NotSeven /\ [Next]_x => NotSeven'
  BY DEF NotSeven, Next
<1>. QED
  BY <1>1, <1>2, PTL DEF Spec
====
