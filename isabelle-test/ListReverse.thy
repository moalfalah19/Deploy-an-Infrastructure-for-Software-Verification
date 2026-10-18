theory ListReverse
  imports Main
begin

lemma rev_rev: "rev (rev xs) = xs"
  apply (induction xs)
  apply simp
  apply simp
  done

end
