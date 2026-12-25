# veccache-cli

A local cache for text-to-vector responses. Each request is keyed by a
SHA-256 digest of the normalized input text plus the model name, so asking
for the same string twice costs one SQLite lookup instead of a network
round trip. Everything lives in a single file you can copy or delete.

## Quick start

    git clone https://github.com/r-dosaaf/veccache-cli
    cd veccache-cli

    python -m veccache put "restart the cron worker at 02:15" \
        --vector 0.12,-0.44,0.90 --model mini-embed --db cache.db

    python -m veccache get "restart the cron worker at 02:15" --db cache.db

Sample output on a hit:

    {"dim": 3, "hit": true, "hits": 1, "key": "b41d0f...", "model": "mini-embed", "vector": [0.12, -0.44, 0.9]}

A miss prints `cache miss` on stderr and exits 1, so shell pipelines can
branch on it without parsing anything.

## How it works

The key is `sha256(model + "\x00" + normalize(text))`. Normalization only
collapses whitespace runs, which keeps `"a  b"` and `"a b"` on the same
entry without touching punctuation or case. Vectors are stored as JSON text
next to their dimension, so a corrupted row stays readable with the
`sqlite3` shell and never needs a custom decoder.

Schema, version 1:

    meta(key, value)                              -- schema_version and misc flags
    vectors(key, text, model, dim, vector, created_at, hits)

`hits` is incremented on every successful `get`. Treat it as a rough
popularity signal, not a metrics pipeline.

## Commands

| command | what it does |
| --- | --- |
| `get TEXT` | look up an entry, print JSON, exit 1 on miss |
| `put TEXT --vector V` | insert or replace an entry |
| `stats` | entry count, per-model counts, oldest timestamp |
| `prune` | drop entries by age or by count |

Flags that matter:

| flag | default | notes |
| --- | --- | --- |
| `--db PATH` | `cache.db` | created on first write |
| `--model NAME` | `default` | part of the cache key |
| `--miss-ok` | off | exit 0 on miss, print `{"hit": false, ...}` |
| `--older-than SEC` | unset | prune entries older than this |
| `--max-entries N` | unset | keep only the N newest entries |

## Output format

`get` and `put` print one JSON object per line with sorted keys, so `diff`
and `jq` behave predictably. `stats` prints a small object:

    {"entries": 128, "models": {"mini-embed": 128}, "oldest": 1735689600.0}

## Project layout

    veccache/store.py   schema, hashing, put/get/prune
    veccache/cli.py     argparse front end
    tests/              unittest coverage for both layers

## Development and tests

    python -m unittest discover -s tests -v
    python -m compileall -q veccache

No dependencies outside the standard library. Python 3.10 or newer.

## Limits

`prune --max-entries N` keeps the N rows with the largest `created_at`, and a
repeated `put` refreshes that timestamp, so frequently refreshed text is the
last thing dropped. There is no eviction beyond `prune` and no locking beyond
what SQLite already provides. There is also no notion of vector freshness: if
the upstream model changes, delete the row or bump `--model`, because the
model name is part of the key. Released under the MIT license; see LICENSE.
