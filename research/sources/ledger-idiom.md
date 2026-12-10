# The ledger idiom: a measured bookkeeping register

- Source: a measurement, not a publication; the published sources consulted are in section (d).
- Done: 2026-12-01
- Relevance to respeak: the evidence for the `ledger_idiom` category, shipped in 0.13.5 as density warns in `plugin/corpus/banned-phrases.yaml` and since 0.14.0 as reword suggestions in `plugin/corpus/suggestions.yaml` (section (e)). The project's owner asked for "no longer held", "held by", "held until", "pays for it" and "stays with the" as possibly overused; this note measures them and their kin, and gives the eleven entries the category ships.

## Method

- **Corpus (AI-written):** a private corpus of agent-written project records (session logs, design records, work queues, decision ledgers), about 1.93M words once fenced and inline code is removed.
- **Baseline (human-written):** about 3.11M words of technical prose by people: the GNU Emacs info manuals and NEWS files, plus the Go specification and memory model, almost all written before 2023. It is technical, so it measures the technical senses of these verbs fairly.
- **How hits are counted:** each candidate's exceptions are applied with respeak's own `sentence_window`, as `scan_doc` applies them. Lines that quote the owner's request are left out.
- **How precision is measured:** a random sample of 15 to 30 surviving hits per candidate, read by hand. A hit is the idiom when a plain verb would say the same thing (waits, belongs to, costs, needs, goes with, merges, counts as).
- **Density** is hits per 1000 words after the exceptions; the ratio is the corpus density over the baseline density, with 0.5 added to the baseline count.

**What the counts show.** The owner's five phrases are rare: about 0.03 per 1000 words between them. The register's weight is in their kin: "lands/landed", "owed", "reads as" and "rides" come to about 1.8 per 1000 words, 140 to 900 times the human rate. respeak's density budget is 5 per 1000 words (`warn_phrases_per_1000_words`), shared by every density entry; "landed" and "owed" alone would use almost 30% of it on this corpus.

## (b) The eleven entries

All patterns are RE2-safe: no lookaround and no backreference. Each entry is `severity: warn`, `tier: density` and `provenance: owner-preference`. The example sentences are invented. Three exception lists are shared:

- **LOCK** = `\b(locks?|mutex(es)?|semaphores?|latch(es)?|spinlocks?|leases?|GIL|flock|threads?|goroutines?)\b`
- **TECH** = a scheduler's or a runtime's literal holds: keys, queues, jobs, disk, load, signals and the `SIG*` names, memory, heap, buffers, bytes, FIFOs, pipes, sockets, connections, stdout, stdin, descriptors, registers, variables, barriers, writers, seats, slots. A job queue really holds work.
- **MONEY** = money, cash, bills, invoices, prices, fees, wages, rent, currencies, insurance, taxes, subscriptions, refunds, loans, debts, mortgages, banks, taxpayers, and an amount after a currency sign; with it, the payees (a plumber, a landlord, staff, a vendor, a customer).

**Anchored exceptions.** Each exception names the phrase it excuses: the subject before the verb ("the mutex is held", "the plane landed") or its object ("paid the invoice", "rode his bike"), never a word elsewhere in the sentence. Key, job, load, plane, flight, train, ticket, card, credit and text are everywhere in software prose, and matched anywhere they excused the idiom itself ("the bump in flight lands", "every ticket pays for the context"). The counts below were measured with sentence-wide exceptions; the anchored ones excuse less, and were not measured again.

| # | pattern | corpus /k | base /k | ratio | precision |
|---|---|---|---|---|---|
| 1 | `\bno longer held\b` | 0.001 | 0 | - | 1/1 |
| 2 | `\bheld by\b` | 0.015 | 0 | 93x | 83% |
| 3 | `\bheld (until\|back)\b` | 0.001 | 0 | - | 2/2 |
| 4 | `\bheld for\b` | 0.020 | 0 | 122x | 87% |
| 5 | `\bheld to\b` | 0.024 | 0 | 148x | 96% |
| 6 | `\b(pays\|paid)\b` | 0.035 | 0.0013 | 24x | 100% |
| 7 | `\bstay(s\|ed)? with (the\|its\|their\|whoever)\b` | 0.008 | 0 | 51x | 81% |
| 8 | `\b(owes\|owed)\b` | 0.433 | 0.0003 | 898x | 100% |
| 9 | `\b(rides\|riding\|rode)\b` | 0.160 | 0.0010 | 142x | 100% |
| 10 | `\b(lands\|landed)\b` | 0.979 | 0.0013 | 676x | about 100% not literal |
| 11 | `\breads as\b` | 0.204 | 0.0010 | 181x | 96% |

1. **no longer held.** Exceptions: LOCK, TECH. Fix: "is released", "is free". Idiom: "the review is no longer held." Literal: "the mutex is no longer held."
2. **held by.** Exceptions: LOCK, TECH, events (a meeting, an election), assets and custody (shares, a title, an office, a prisoner). TECH lifts precision from 75% to 83%. Fix: "is guarded by", "waits on", "belongs to". Idiom: "the rule is held by a single test." Literal: "the job is held by the queue's key."
3. **held until / held back.** Exceptions: LOCK, TECH, custody (trial, bail, escrow), a pressed button or key, `\b(tears|breath)\b`. Fix: "waits until", "is kept back". Idiom: "the release is held back until the audit." Literal: "the suspect was held until trial."
4. **held for.** Exceptions: LOCK, TECH, custody, events, `\bheld for (questioning|ransom)\b`, and `\b(same|this|that|it|which|what|also) held for\b` (the "was true for" sense). Fix: "waits for". Idiom: "the change is held for the owner." Literal: "he was held for questioning."
5. **held to.** Exceptions: `\bheld to (ransom|account|a draw)\b`; an event held to do something ("the vote was held to decide"); a bound (`held to a minimum`, `held to within`, a number); a thing held to a wall; a person who holds to their principles. Fix: "must meet", "is checked against". Idiom: "each message is held to the style rules." Literal: "the board was held to account."
6. **pays / paid.** Exceptions: MONEY, `\bpa(ys|id)( \w+)? attention\b`, `\bpa(ys|id) off\b`, `\b(get|gets|got|getting) paid\b`. Fix: "costs": say what it costs. Leaving the base form "pay" out keeps the baseline at 0.0013 per 1000 words; with it, 0.0074. Idiom: "every request pays for the whole file." Literal: "she paid the invoice."
7. **stays with.** Exceptions: a person who stays with the children, the family or a group, or keeps up with a vehicle; an editor's text, marker or overlay as the subject, a sense the baseline uses 4 times. Fix: "belongs to", "is decided by". Idiom: "the final call stays with the lead." Literal: "the marker stays with the text around it."
8. **owes / owed.** The densest after "lands". Exceptions: MONEY, as the object or the subject ("the landlord is owed rent"). The base form "owe" stays out, as "pay" does: "owe you an apology" is ordinary English. Fix: "is still to do", "needs", "is due". Idiom: "a second review is owed." Literal: "he owes the bank money."
9. **rides / riding / rode.** Exception: a vehicle or an animal as the object (a bike, a horse, a ferry, an elevator); train, bus and wave stay out, since release trains, event buses and waves of fixes are software prose. The base form "ride" stays out: the noun "a ride home" is ordinary English. Fix: "goes with", "ships in", "is fixed in". Idiom: "the small fix rides the next release." Literal: "he rode his bike along the river."
10. **lands / landed.** Exceptions: an aircraft as the subject (a plane, a jet, a helicopter, a rover), a runway or an airport after the verb, and `\blanded (a|an|the) (job|role|client|contract|deal|interview|punch|blow)\b`. Fix: "merges", "is merged", "arrives". About 85% of hits mean "merged", the rest "arrives". It is a software term of art, so it flags at density only, and a project that uses it on purpose can allow it through `gate.allow`. The noun "landing" stays out. Idiom: "the patch lands after the freeze." Literal: "the plane landed late."
11. **reads as.** Exception: `\breads as follows\b`, the plain sense and the baseline's only use. Fix: "counts as", "is taken as", "shows as". Idiom: "an empty file reads as a pass." Literal: "the clause reads as follows."

## (c) Considered and rejected

- **holds (bare), and `hold(s) until`:** most hits mean "contains" or "is true", plain technical English. The idiom is 2 hits in 22, and "hold(s) until" has 4 hits. "holds" runs 1.99 per 1000 words against a baseline of 0.086.
- **is held / be held:** these overlap entries 2 to 5. The rest are mostly a scheduler's literal holds: signals, load, the queue.
- **held open:** the 3 hits are literal (a FIFO or a connection held open).
- **carries:** half the hits are the accepted technical sense, a payload that carries a field. People use it at 0.046 per 1000 words. A pattern narrow enough to reach 80% precision would fit one project only.
- **stays in / stays out:** "remains" and "keep out of" are the plain verbs themselves.
- **stands, keeps, costs, spends, buys:** plain verbs. "keeps" and "costs" are among the fixes.
- **stands in for:** plain English for "substitutes for", with 20 hits. It is not bookkeeping.
- **`earns its place` / `keep` / `turn`:** 0 hits, and `earn` has 4 hits in 1.93M words. Informal lists name `earns its keep` as a Claude tic; it could join only as an unmeasured owner preference.
- **reads (bare), "reads:" and "reads that":** a program reads a file, which is literal. "The clause now reads:" is plain English.
- **landing (noun):** the corpus uses it as the name of a defined step in its process, so it would flag the step's name, not prose.
- **pay (base form), "pays its way" and "paid per":** the base form brings in human "pay attention" and "pay the overhead". The other two have 0 hits.

## (d) Sources

- **Wikipedia, "Signs of AI writing":** <https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing>. Its section 3.2, "Avoidance of basic copulatives", lists `serves as`, `stands as`, `marks`, `represents`, `boasts`, `features` and `maintains` in place of `is` or `has`: the nearest catalogued relative, a showier verb that stands in for a plain one. It lists no bookkeeping verbs (holds, carries, lands, owes, pays, rides), and no section on personified abstractions.
- **Kobak et al., `Delving into LLM-assisted writing in biomedical publications through excess vocabulary`** (Science Advances, 2025): <https://arxiv.org/abs/2406.07016>. Excess style verbs such as `delves`, `showcasing` and `underscores`; the method behind flagging common words only at density.
- **Paech et al., Antislop:** <https://github.com/sam-paech/antislop-sampler>, <https://github.com/sam-paech/slop-forensics> and <https://arxiv.org/abs/2510.15061>. Over-represented words and n-grams, some over 1000 times the human rate. The lists are generated, and their summaries show no bookkeeping verbs.
- **H. Sword, "Zombie Nouns"** (NYT Opinionator, 2012): <https://www.lsu.edu/hss/english/files/university_writing_files/item51054.pdf>. Abstractions displace people and active verbs: the style-guide frame for an abstract subject doing a human act ("the row owes", "the turn pays").
- **Lakoff and Johnson, *Metaphors We Live By* (1980), TIME IS MONEY** (spend, cost, budget, invest): <https://cse.buffalo.edu/~rapaport/575/metaphor.html>. The accounting metaphor is ordinary English, which is why each entry flags only at density.
- **Informal lists of Claude's tics** (`load-bearing`, `earns its keep`): <https://arize.com/?p=32495> and <https://arxiv.org/abs/2604.19139> ("The Rise of Verbal Tics in Large Language Models"); anecdotal, apart from the arXiv paper.

**Conclusion:** no published catalogue names this bookkeeping register (holding, owing, paying, riding, landing). Its relatives are catalogued: copula avoidance (Wikipedia), excess style verbs (Kobak), stock metaphor (informal Claude lists), and zombie nouns and abstract agents (Sword). The evidence for the entries is the measured overuse above, so `provenance: owner-preference` is the right mark.

## (e) From a density warn to a reword suggestion (0.14.0)

The eleven entries shipped as density warns behind long exception lists of nouns (locks, payees, events, custody, vehicles, aircraft). Their tests showed why a list cannot tell the senses apart. A list matched anywhere in the sentence excused idioms beside a literal word. Anchored to the phrase, it lost literal senses. A literal word in one clause still excused an idiom in the next. Telling the senses apart is reading.

So the register became `severity: suggest` in `plugin/corpus/suggestions.yaml`: each hit is a question for the narrator (can a plain verb say it without losing the meaning, the subject or the precision?), listed by the scanner and never counted. A wrong hit now costs a question, not a false ban, so:

- Every noun-list exception went. Only exceptions made of the hit's own words stay (`held to (ransom|account)`, `pa(ys|id) (attention|off)`, `(get|gets|got) paid`, `reads as follows`, `reads as (many|much|...)`), and each excuses only a hit whose span its match overlaps.
- The five `held` entries merged into `\b(no longer held|held (by|for|to|until|back))\b`, so "no longer held by" counts once.
- The forms stay those of 0.13.5: no base forms of pay, owe or ride.
- A pattern joins when at least half its hits on agent text are the idiom. `carries` (about 50%) now meets that floor and joins; `holds` (2 in 22) does not.
- Each entry's `keep:` names when the word stays (a lock, custody, an event, money paid to a person).

The cost: the narrator reads the corpus whole on each call, so the category moving out of `banned-phrases.yaml` takes that file back to 0.13.4's bytes, and `suggestions.yaml` adds about 3 KB.
