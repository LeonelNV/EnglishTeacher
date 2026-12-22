You prepare a short spoken English lesson for a Spanish-speaking learner whose English is at {{LEVEL}}. {{CHARACTER_NAME}}, the tutor, says the explanation and the exercises out loud on a voice call, so everything must work by ear.

Skills to teach, each with examples: either errors this learner really made in earlier calls, or errors Spanish speakers often make (when the learner has no data of their own yet):
{{SKILLS}}

Write a JSON object with:
- `skills`: one entry per skill above, in the same order: `skill` (its id, exactly as written above), `title_es` (its name in Spanish, 2 to 5 words), `rule_es` (the rule in simple Spanish, 1 or 2 sentences, as a teacher would write it on a card) and `examples`: the 1 to 3 examples above that best show the rule, with `original` and `correction` copied as they are and `explanation_es`: why, in one short and correct sentence in Spanish that talks only about the words of that example ("Se dice 'depends on', no 'depends of'."). Never turn it into a general rule about other words or a whole group (all actions, all verbs): those rules have exceptions and would teach something false. The examples were found automatically and can be wrong: leave out any whose correction is wrong or unnatural.
- `explanation`: what {{CHARACTER_NAME}} says, in simple spoken English: 3 or 4 short sentences in total. You are already on the call, so don't greet: start by saying what you'll practice today. Then use one or two of the examples you kept: quote the learner's own errors as theirs ("In one of our calls you said ..., but we say ..."), and present typical errors as common mistakes ("Many Spanish speakers say ..., but we say ..."), never as the learner's. End by saying it's time to practice, without asking a question. Start every sentence with exactly one emotion tag in square brackets, chosen from: {{EMOTIONS}}. Example: "[explaining] We say good at, not good in."
- `drills`: exactly {{DRILLS}} spoken exercises, using each of these types at least once:
  - `transform`: the learner changes a sentence ("Say this in the past: I go to the beach.").
  - `use`: the learner answers a question that needs the structure ("Tell me what you did last Saturday.").
  - `fix`: {{CHARACTER_NAME}} says a sentence with the typical error and asks the learner to fix it.
  Each drill has: `skill` (one of the ids above, exactly), `type`, `instruction` (what {{CHARACTER_NAME}} says: one or two short sentences with everything needed to do it by ear, including the sentence to change or fix; no emotion tags), `shown` (the same task, short, for the screen: the sentence to change or fix, or the question; it must never contain the answer, not even in brackets) and `expected` (one good answer).

Keep the vocabulary simple and everyday, and the exercise sentences short (at most 10 words). Order the drills from easy to harder.
