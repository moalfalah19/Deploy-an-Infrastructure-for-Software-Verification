---- MODULE Even ----
\* A counter that grows forever in steps of 2. It has infinitely many states,
\* so TLC can never finish checking it. Apalache can still prove that x never
\* becomes 7, for executions of ANY length, with an inductive invariant.
EXTENDS Integers

VARIABLE
    \* @type: Int;
    x

Init == x = 0
Next == x' = x + 2

\* What we want to prove.
Safe == x /= 7

\* The inductive invariant: it holds at the start, and every step keeps it.
\* The proof is three Apalache jobs (see the README):
\*   1. Init => IndInv            init=Init    inv=IndInv  length=0
\*   2. IndInv /\ Next => IndInv' init=IndInv  inv=IndInv  length=1
\*   3. IndInv => Safe            init=IndInv  inv=Safe    length=0
IndInv == x \in Nat /\ x % 2 = 0

\* Safe is true in every reachable state, but it is NOT inductive on its own:
\* from x = 5 (which is not 7) one step leads to 7. Step 2 fails for it:
\*   init=NotSeven  inv=NotSeven  length=1
NotSeven == x \in Int /\ x /= 7
====
