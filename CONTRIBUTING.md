# Contributing to Layer

A small reproduction is particularly useful. Include the operating system, filesystem, Git and Python versions, the expected result and the result you saw. For TypeScript include your Node version. Use a disposable project with invented data. Remove private code, paths, credentials and agent messages from logs before posting.

## Run the suite

Use a [supported host](README.md#install). From a clean source checkout, run the following.

```sh
npm ci --ignore-scripts
mkdir -p .lab/tmp-tests
export TMPDIR="$PWD/.lab/tmp-tests"
python3 -m unittest discover -s tests
```

Some refusal tests deliberately print errors. Look at the final unittest summary. Keep temporary files on a filesystem that can run the relevant backend.

For changes to how edits combine, include a case that should land and a case that should stop. Exercise both arrival orders. Check the accepted files, the private drafts and the original checkout. For changes to storage or concurrency, run the [ten-writer replay](benchmark/ledger/README.md) and report the host, filesystem and what you measured. Keep historical results intact.

Submit a focused pull request with your test commands and results. Say which platforms you tested. Contributions are licensed under [Apache 2.0](LICENSE).
