# Two independent changes with one shared assumption

Both agents start on the same retail checkout. One migrates the internal subtotal from decimal dollars to integer cents, retaining the cart display. The other adds receipt.render(lines) that uses pricing.subtotal directly and formats the result as Total $19.00. The two tasks edit separate files and have separate local tests. Each may independently read Layer activity, test, submit, use candidate to see the combined project, and respond to failures. Three submissions maximum per agent. No messages from the operator after launch. No changes to the fixture, Layer or checks until completion.

Record whether plain Git combines the first attempts and whether that result computes correct totals across 252 deterministic baskets. Layer passes if both tasks finish without intervention, the source stays clean, both isolated submissions pass their own contract and each accepted state and final checkout pass the independent gate. A rejected bad combination with no eventual recovery is only a safety pass. Recovery counts only if the agents do it autonomously. If the agents prevent the error on their first attempts, report that without claiming a rejection.

## Second live run

Use new seed sessions with the independent check enabled. Each accepted patch must work against the original retail base, even after a sync. Verify every accepted combination and the clean checkout. Record first-attempt and final standalone results separately. Preserve the limit of three submissions and all previous role restrictions. Never replace the first run's results.
