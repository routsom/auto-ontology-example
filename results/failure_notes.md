## Why the ontology arm failed: hand analysis

Written after the run from the transcripts in
`results/ontology/20261218T195526Z/answers.jsonl`. Counts are attempts (120 in
all, 3 per question). Nothing in the ontology, the questions or the harness was
changed because of what is written here.

### 1. Revenue answers that left out refunds (11 of 15 wrong revenue answers)

The certified Invoice term says revenue is net of refunds, and the certified
"Revenue by month" SQL attribute subtracts processed refunds. In 11 of the 15
wrong answers to revenue questions (B01, B02, B03, B09, B10, C02, C03, C09),
the SQL sums non-void invoices and never touches `refunds`. In all 11,
the SQL `ask_question` ran had no refunds either, often while saying it followed
"the Finance-certified definition". The outer agent passed it on, sometimes
reformatted. Status filtering (paid or open) and attribution by `period_start`
were nearly always right, so the agent read the definition. It applied the
filter but missed the subtraction. The same questions got the refunds right in
other repeats, so this is inconsistent at temperature 0, not a missing term.

### 2. Refunds attributed through the wrong join (4 answers)

C01 (all 3 repeats) and C03 (one) did subtract refunds, but joined them to
invoices in the period (`LEFT JOIN refunds ON invoice_id`) instead of
attributing each refund to the month it was processed (`created_at`), as
`DEFINITIONS.md` requires. One C01 repeat attributed invoices to billing
entities through `orders.billing_entity_id` rather than
`invoices.customer_id`. The layer has no relationship from
`invoices.customer_id` to `billing_entities`: compilation inferred only 3
joins (see `certification_log.md`). The right path was stated only in column
descriptions.

### 3. "Active user" not found by search (B08, C07: 5 refusals)

The Active user definition lives in the Login term's description and in an
"Active users" SQL attribute. It is not a term of its own: v1.3.0's API cannot
create terms. `search_terms` matched nothing for "active", "active user" or
"active users". Across the run, 378 of 501 `search_terms` calls returned no
terms. In C07 the agent spent its 12 tool calls searching, never called
`ask_question`, and refused in all 3 repeats. In one repeat it concluded that
an active user was a seat holder. The definition was certified, but the
agent could not find it.

### 4. Tool budget exhausted (21 of 120 attempts)

21 attempts used all 12 tool calls, mostly on repeated `search_terms` calls;
16 of them then refused. 7 of those were answerable questions: the 3 C07
and 2 B08 refusals above, plus one each for C05 and C08. The other 9 were
group D questions, where refusing is correct. A larger budget might rescue some answerable questions.
The budget was fixed before the run and is the same cap for every question.

### 5. `check_answerable` did not separate answerable from unanswerable

40 attempts called `check_answerable`. It returned coverage 0.0 for all 11 calls
on group D questions, and also for 20 of 26 calls on answerable group B and C
questions (for example B01, revenue in June 2026, with the certified "Revenue
by month" attribute listed as its candidate). Coverage 0.0 was behind
refusals in B08 and C09. This step's structured-output call is one of those
NVIDIA's hosted endpoint rejects (`unknown field guided_json`, see `NOTES.md`)
before Auto Ontology falls back. That may explain the flat scores, but this
run does not show it.

### 6. Unanswerable questions answered with a proxy (D03, D07, D10: 9 attempts; D09: 1)

The agent invented numbers more often with the ontology (10 of 30 group D
attempts) than without it (3 of 30). In each case `ask_question` produced the
proxy and the outer agent passed it on:

- D03 "employee headcount": `COUNT(*) FROM users`, because the certified User
  description reads "a person with a login, belonging to one account". It
  does not say these are customers' users, not Northwind staff. A gap in a
  description the author certified.
- D07 "website visitors": web logins. The baseline did the same.
- D10 "cloud hosting cost per customer": non-void invoice total per billing
  entity, which is revenue, not cost.
- D09 "revenue in March 2027": one repeat returned 0 because no invoices
  exist for that month.

`check_answerable` had returned 0.0 for some of these, but it returns 0.0 for
answerable questions too (section 5), so the agent had no usable signal.

### 7. Smaller issues

- **Final SQL rewritten after `ask_question`:** in 36 of 88 attempts the
  final SQL differs from the last SQL `ask_question` ran. B10 hard-coded
  `ask_question`'s two numbers (`SELECT 718476.0 / 127`).
- **Binder errors:** C02 and C04 each had a repeat whose final SQL referenced
  a column that does not exist (`invoices.billing_entity_id`,
  `refunds.customer_id`).
- **Bad `conversation_id`:** some attempts passed `conversation_id: "None"`
  to `ask_question`, got HTTP 422, and recovered by calling it again.

### What this says about the layer

The certified definitions changed what the agent computed. Group B went from
0 of 30 to 18 of 30 attempts using the Finance reading, and no answer used the
Sales reading. What remains falls into three groups:

- **The model applied the definition only partly** (sections 1 and 2).
- **The layer could not express or surface something:** few relationships,
  no separate Active user term, a weak search, and a flat `check_answerable`
  (sections 2, 3 and 5).
- **One description could have ruled out a wrong reading but didn't**
  (section 6, D03).

None of these was fixed for this run, because fixing them after seeing the
results is the tuning the method rules out.
