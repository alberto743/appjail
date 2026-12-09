# Adds `class` (A..D), `verdict`, `basis`, `note` and `also_check` to findings-master.json.
# usage: jq -f classify.jq --slurpfile cur curation.json --rawfile els elsewhere-hints.tsv findings-master.json
($cur[0] | del(._doc)) as $c
| ($els | split("\n") | map(select(length > 0) | split("\t")) | map({key: .[0], value: ((.[1] // "") | split(" ") | map(select(length > 0)))}) | from_entries) as $e
| map(
    . as $f
    | ($c[$f.uid] // null) as $m
    | ($e[$f.uid] // []) as $also
    | (if $m then
         (if $m.verdict == "relevant" then {v: "relevant", w: 1.0}
          elif $m.verdict == "pattern_persists" then {v: "pattern_persists", w: 0.5}
          else {v: "no_longer_relevant", w: 0} end)
       elif $f.status | IN("open_at_head", "open_code_unchanged") then {v: "relevant", w: $f.w}
       elif $f.status == "changed_likely_open" then {v: "likely_relevant", w: $f.w}
       elif $f.status == "needs_judgement" then {v: "unclear", w: $f.w}
       else {v: "no_longer_relevant", w: $f.w} end) as $x
    | .verdict = $x.v
    | .basis = (if $m then "manual" else "mechanical" end)
    | .note = ($m.note // null)
    | .also_check = $also
    | .class = (if ($x.v | IN("relevant", "likely_relevant")) then "A_still_relevant"
                elif $x.v == "pattern_persists" then "B_may_apply_elsewhere"
                elif $x.v == "no_longer_relevant" and ($also | length) > 0 then "B_may_apply_elsewhere"
                elif $x.v == "no_longer_relevant" then "C_no_longer_relevant"
                else "D_unclear" end)
    | .score = (if $f.w > 0 then (($f.score / $f.w) * $x.w * 10 | round / 10) else $f.score end)
  )
| sort_by(-.score)
