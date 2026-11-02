# No hard-coded values in docs

A value that can change lives in one place, its source: data table, config, ini, settings, code constant. A doc names
the source (`DT_WeaponStats.csv` row `Rifle`, column `MaxRangeCm`), never copies the number: a copy goes stale and is
then trusted. Code too.

- May stay: a dated measurement (value, date, conditions); a frozen record (plan, review, evidence, commit message), never updated.
- Readers need the value in the doc (a policy, a manual): generate that part from the source.
- A spec may propose a value; once in its source, living docs name the source.
- Changing a value: change the source and its test, then grep living docs (rules, status, queues, README) for the old number.

