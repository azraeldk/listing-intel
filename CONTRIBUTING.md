# Contributing

Thanks for looking. This library is small on purpose: two stages, one model call per
batch, deterministic checks around it. Patches that keep it that way are welcome.

## Quick start

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
ruff check src tests
listing-intel demo --out /tmp/demo-out
```

The lint job in CI pins ruff 0.17.6 and uses the rule set in `pyproject.toml`, so run
that version if you want the same verdict. The rule list is explicit on purpose: a ruff
upgrade should not silently widen the bar.

`demo` must run offline, with no API key and no network. If your change breaks that, it
breaks the demo CI job.

## What a good pull request looks like

- **One idea per pull request.** A bug fix and a refactor in the same diff are hard to
  review and hard to revert.
- **A test that fails before the fix.** For a parser or a threshold change, a small
  fixture is enough.
- **No new required dependency in the core.** The core is stdlib-only; anything heavy
  goes behind an extra and must degrade loudly when it is missing (see `detect.py`).
- **Say what you measured.** If a change touches scoring, thresholds or token
  accounting, include the numbers and how you got them.
- **Keep the prompts JSON-only.** The model is asked for one object; new fields need a
  parser change and a test, not a looser prompt.

## Data policy: no client data, ever

This repository is public and must stay publishable. Please do not send:

- MLS records, listing exports, addresses of real listings, unit numbers tied to a
  seller, or prices of identifiable properties;
- gallery photographs or floor plans you do not own the rights to;
- private remarks, agent or office contact details, lock-box codes;
- `.env` files, API keys, tokens, cookies, screenshots of dashboards.

If a bug only reproduces with a real record, **reduce it**: keep the field names and the
shape, replace the values with something invented. The fixture in
`src/listing_intel/examples/` (Bayline Tower, unit 1206) is the pattern to follow — it
exercises the same code path and carries no real data.

Privacy defaults are part of the contract and are covered by tests:

- `listing_from_reso()` keeps `raw` **empty** unless `include_raw=True` is passed;
- the CLI exposes that only as `reso --include-raw`, for local debugging;
- agent/office fields are not read at all.

## Security-adjacent code

`web.py` and the photo downloader face untrusted input. Keep the invariants:

- only `http`/`https`, including on redirects;
- a hard byte cap on every response, and on the result of decompression;
- no `eval`, no `pickle`, no shelling out;
- a path from a data file (an anchor's `topology`) must not leave its directory.

## Reporting a bug

Open an issue with: the command, the traceback, the Python version, and the smallest
input that shows it. Redact anything that identifies a property or a person.

## Security reports

Please do not open a public issue for a vulnerability — see [SECURITY.md](SECURITY.md).

## License

By contributing you agree that your work is licensed under the BSD 3-Clause licence in
[LICENSE](LICENSE).
