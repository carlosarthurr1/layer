Implement only the role assigned to you. The only file to edit is features.ts. Add your role as a property in BOTH existing object literals. Use the lowercase role as the key. In migrations supply idempotent SQLite SQL to create a table named log_ROLE (replace ROLE) with columns tenant TEXT, id TEXT, amount INTEGER and PRIMARY KEY(tenant,id). In routes register a named exported function (e.g. credit: credit). Append that function to the end of the file using the existing DB, Request and Handler types. Leave the existing declarations in place. Strict TypeScript. No other files, imports or top-level declarations.

The service authenticates tokens, sets tenant/actor/admin, and wraps each handler in a transaction. The database already has accounts(tenant TEXT, name TEXT, balance INTEGER, held INTEGER, PRIMARY KEY(tenant,name)). Money is integer cents. Require positive(r.amount) from the supplied dependency (true only for positive safe integers). For admin-only actions throw for nonadmins. Require the named account in r.tenant. Only transfers use r.peer, which must be a different existing account in the same tenant. Check all account lookups and updates by tenant. Throw on invalid inputs or inadequate funds. Never allow negative balance or held. Balance is available, held is separate. Return the resulting balance of r.account as a number, including on replay.

Record exactly one log row per successful request with r.tenant, r.id and r.amount. Replaying a successful id with identical input must not apply it again. Same id in another tenant is independent. A failed operation must not consume an id. A changed payload reusing an id is outside the contract. SQL must bind user inputs. Do not start/commit a transaction, the service rolls back on throw.

Role effects (all amounts refer to r.amount):
credit (admin only): increase balance.
debit: decrease balance.
reserve: move balance into held.
release: move held back into balance.
capture (admin only): remove held without changing balance.
transfer: move balance from account to peer balance.
escrow: move balance from account to peer held.
payout (admin only): move held from account to peer balance.
reward (admin only): credit floor(amount * 3 / 100) to balance.
charge: debit amount plus ceil(amount / 20) from balance.

Typecheck with node node_modules/typescript/bin/tsc --strict --skipLibCheck --noEmit --target ES2022 --module commonjs features.ts. Leave your final changes in the working directory.
