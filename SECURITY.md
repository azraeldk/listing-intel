# Security policy

## Reporting a vulnerability

Do not open a public issue. Use GitHub's private reporting form:
**Security → Report a vulnerability** on
<https://github.com/azraeldk/listing-intel>, or write to the maintainer listed on the
repository profile.

Please include: what you did, what happened, what you expected, the version or commit,
and the smallest reproduction you have. A redacted description is better than a zip of
someone's listing data.

You can expect an acknowledgement within a few days and a decision on severity shortly
after. There is no bug bounty.

## Supported versions

The latest release receives fixes. This is a 0.1.x library; there are no long-lived
branches.

## Handling API keys

The library never stores or prints a key. It reads one from the environment:

| Provider | Variable |
|---|---|
| `zai` | `ZAI_API_KEY` (fallbacks: `GLM_API_KEY`, `ZHIPU_API_KEY`) |
| `nvidia` | `NVIDIA_API_KEY` |

A key is **scoped to its provider**: `api_key_from_env("nvidia")` only looks at
`NVIDIA_API_KEY`, so a Z.ai token is never sent to another host, and
`VisionClient.for_provider()` resolves the key itself.

Rules that keep keys out of logs and repositories:

- never pass a key on the command line — `--api-key` exists for tests, but it lands in
  the process list and in shell history;
- keep `.env` out of git (it is in `.gitignore`);
- a key in a bug report, a screenshot or a commit is a key to rotate.

## What the library does with untrusted input

Remote input is treated as hostile by default:

- `web.py` and the photo downloader accept `http`/`https` only, including redirects, so a
  `file://` target cannot be reached;
- every response is read with a byte ceiling (10 MB for a page, 25 MB for an image) and
  gzip output is capped as well, so a decompression bomb fails instead of expanding;
- an anchor's `topology` path is confined to the library directory; an absolute path
  requires an explicit opt-in flag;
- RESO records are reduced to known fields; the raw record is not kept unless asked for,
  and agent contacts, private remarks and lock-box data are never read;
- the model output is parsed as JSON and validated; it cannot execute anything.

Nothing here is a sandbox. If you run this against an untrusted URL set, run it with
normal process isolation and a network policy.
