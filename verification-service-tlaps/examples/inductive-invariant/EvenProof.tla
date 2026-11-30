---- MODULE EvenProof ----
\* A TLAPS proof that the counter in Even.tla never becomes 7.
\* The Apalache jobs in the README check the same three steps for this one
\* spec; this proof is checked by TLAPS and holds for executions of any length.
EXTENDS Even, TLAPS

Spec == Init /\ [][Next]_x

THEOREM SafeTheorem == Spec => []Safe
<1>1. Init => IndInv
  BY DEF Init, IndInv
<1>2. IndInv /\ [Next]_x => IndInv'
  BY DEF IndInv, Next
<1>3. IndInv => Safe
  BY DEF IndInv, Safe
<1>. QED
  BY <1>1, <1>2, <1>3, PTL DEF Spec
====
