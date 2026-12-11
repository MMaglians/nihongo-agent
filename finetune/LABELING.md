# Router labelling policy (week 10)

Labels come from `EXPECTED_ROUTE` in `src/nihongo_agent/evaluation_v1.py` (v1 eval, 2026-11-06).
The v1 eval labelled "days of the week", 読みます and 覚えます as `recupera`: the dictionary only has
dictionary forms, lessons live in my notes. This file makes that implicit rule explicit.

- `usa_tool`: meaning or reading of ONE Japanese word in dictionary form; a quiz request;
  an answer to a quiz question (a letter A-D); progress and review of wrong words.
- `recupera`: any other Japanese-language content: grammar, expressions, groups of words on a
  topic (months, colours...), conjugated verb forms (-masu, -mashita, -te, -nai), and anything
  that explicitly mentions my notes or lessons.
- `rispondi`: everything that is not Japanese-language content: greetings, chit-chat, questions
  about the tutor, general knowledge (Japan as a country included), study method and motivation.

Trade-off: a language question that is not in my notes gets "not in your notes" instead of a
general answer. Accepted: the notes node never invents content (red line of v1).

Test set: the 28 v1 questions plus `test_extra.txt`, written by hand BEFORE generating any
training data and frozen. Training data is synthetic (Gemini) and checked by hand on a sample.

Contamination rule: the v1 notes topics are excluded from training (they are the documented
router failures, so they must measure generalisation). For the extra test set only near copies
are excluded (Jaccard >= 0.7 or containment >= 0.85 on character trigrams, plus every spelling
and reading of its Japanese words): same topic with different wording is allowed, so on day 3
accuracy is also reported separately for the 28 v1 questions and the 30 extra ones.
Label noise: 0 clear route errors and 1 ambiguous label in two hand-checked samples (~110 distinct
training examples; Wilson 95% CI about 0-0.03). Ambiguous by design: Italian-to-Japanese lookups
("come si dice gatto") go to `recupera`, since the dictionary tool only covers Japanese-to-English.
One synthetic message removed by hand from the raw file before training ("appunti sui giorni":
same topic as a v1 router failure, not caught by the phrase list).