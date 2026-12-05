# Releasing

The published repository carries a single squashed commit: the library tree is exported
on its own, never the development history. That is deliberate — early commits of any
project collect scratch data, sample records and half-finished fixtures, and a public
history is not the place to audit them.

## Before a release

```bash
python -m pytest -q                    # all tests
ruff check src tests                   # lint
listing-intel demo --out /tmp/demo     # must work offline, no key
python -m build                        # wheel + sdist
```

Then check the artefacts:

```bash
python - <<'PY'
import zipfile
with zipfile.ZipFile("dist/listing_intel-0.1.0-py3-none-any.whl") as zf:
    names = zf.namelist()
print([n for n in names if "examples/" in n])   # must list the JSON fixtures
print(len(names))
PY
```

## Data check

Run a scan over the tracked files before publishing. Nothing from this list may appear:

- MLS identifiers, addresses of real listings, unit numbers tied to a seller;
- gallery photographs or plans the project does not own;
- bucket names, server names, internal hostnames, private paths;
- keys, tokens, passwords, cookies;
- PNG metadata chunks (`tEXt`, `iTXt`, `zTXt`, `eXIf`) in `docs/assets/`.

The fixtures in `src/listing_intel/examples/` are synthetic (Bayline Tower, unit 1206)
and stay that way.

## Versioning

`MAJOR.MINOR.PATCH` in `pyproject.toml` and in `src/listing_intel/__init__.py`. While the
project is 0.x, a minor bump may change behaviour; the CHANGELOG entry says what changed
and why.

## Publishing to PyPI

```bash
python -m build
twine check dist/*
twine upload dist/*
```

Check that the name is free first:

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://pypi.org/pypi/listing-intel/json   # 404 = free
```

`pip install listing-intel` should work from a clean virtual environment, and
`listing-intel demo` must run without network access even when the package is installed
from the wheel — that is what the packaging job in CI checks.

### A dry run on TestPyPI

TestPyPI is a separate index with separate accounts, so it proves the upload works
without publishing anything:

```bash
python -m twine upload --repository testpypi dist/*
python -m pip install --index-url https://test.pypi.org/simple/ \
    --extra-index-url https://pypi.org/simple/ listing-intel
```

The extra index is needed because TestPyPI does not mirror the dependencies.

### The real upload

Create an API token at <https://pypi.org/manage/account/token/>. Before the project
exists, only an account-scoped token can be created, so the first upload needs one; after
that, scope a token to the project only. Keep the token in the environment, never in a
file in the repository:

```bash
export TWINE_USERNAME=__token__
export TWINE_PASSWORD=pypi-AgEIcHlwaS5vcmc...      # not echoed, not committed
python -m twine upload dist/*
```

A version is immutable once uploaded: 0.1.0 cannot be replaced, only yanked or followed
by 0.1.1. So run `twine check` and the wheel install test before the first upload, not
after.

### Publishing from CI instead

For later releases, use PyPI Trusted Publishing (OIDC) and drop the token entirely:
register the repository and the workflow filename at
<https://pypi.org/manage/project/listing-intel/settings/publishing/>, give the job
`permissions: id-token: write`, and upload with `pypa/gh-action-pypi-publish`. Nothing
long-lived is stored in the repository that way.

## After a release

- tag the commit (`git tag -a v0.1.0 -m "0.1.0"`) and push the tag;
- confirm the README badges resolve (CI, licence, Python);
- confirm the figures in `docs/assets/` render in the GitHub preview.
