# CSV overlap trial

The seed is a single unmodified module from a private project. Its SHA-256 is recorded in each score. The source stays outside this distribution. For a fresh trial use a module providing parseCsvContacts, parseCsv and toCsv with the behavior exercised in csv_check.cjs.

Run `python3 benchmark/csv_trial.py prepare .lab/csv /absolute/path/to/csv.ts`. This creates two sessions at the same revision and freezes implementation and benchmark file hashes. Assign one session per agent using the Layer command prefix from its brief. Each agent may only append one exported function to src/lib/csv.ts and must use parseCsvContacts. No sync, hints, direct edits, retries or repairs are permitted. Submit once per agent and stop.

- In summary, implement contactSummary(text: string) returning total, unique, duplicates and named. Count parsed rows, distinct case-insensitive email addresses, repeats beyond the first and all rows with a name.
- In dedupe, implement uniqueContacts(text: string) returning the first original row per case-insensitive email address, in input order.

Run `python3 benchmark/csv_trial.py score .lab/csv`. The external checker compiles with strict TypeScript and exercises 69 inputs including empty files, quoting, Unicode byte order marks, embedded newlines, duplicate emails and missing names. The scorer checks each standalone change and both orders, compares Git's automatic merge on the exact same tips, then tests an exported result. The Git baseline measures automatic integration only.

To replay the archived submissions with the original input, run `python3 benchmark/csv_trial.py replay /absolute/path/to/csv.ts linux` or replace linux with mac. The archived additions contain only the new functions.
