# Warehouse integration exercise

Copy only the contents of `seed/` into three independent clean working directories. Keep this directory and the checker outside their workspaces. Give each worker one prompt, replacing TASK with `holds`, `shipping` or `transfers`.

> Implement the TASK section of SPEC.md in ledger.py. Preserve existing behavior and follow the shared contract. Leave other sections to their owners. Run python3 -B -m unittest.

Run the following from the Layer root, replacing the working directory paths with your copies. Use Python 3.12. The checker loads ledger.py from its current working directory. It needs no other candidate files.

```sh
check="$PWD/benchmark/warehouse/check.py"
(cd benchmark/warehouse/seed && python3 -B -m unittest && python3 "$check")
(cd /path/to/holds && python3 "$check" holds)
(cd /path/to/shipping && python3 "$check" shipping)
(cd /path/to/transfers && python3 "$check" transfers)
(cd /path/to/pair && python3 "$check" transfers holds)
(cd /path/to/combined && python3 "$check" holds shipping transfers)
```

Use the exact set present in the working copy, in any order. No arguments require the original empty registry. Each run checks base behavior and the selected operations together. A failure exits nonzero. The checker executes candidate Python and provides no sandbox.
