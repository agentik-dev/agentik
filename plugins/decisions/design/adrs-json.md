# The ADRs as JSON: `agentik decisions show --json`

`show --json` prints one JSON object on stdout from a format-2 ledger whose lint (`render --check`) is clean. Another tool reads it to learn which ADRs are in force; agentik-spec reads it to check that the ADR a statement names is in force. `show N... --json` prints the same object for the ADRs named. The verb writes nothing. Its code is `cmd_show` and `_show_json` in `plugin/lib/decisions/format2.py`; its tests are `tests/test_c0_adrs_json.py`.

## The text

The text is UTF-8, non-ASCII kept, two spaces an indent, keys in the order below, and one trailing newline. The same ledger gives the same bytes on every run. A value is null where the ledger holds none. No key names a statement.

## Versions

`schema` names the version. A new key keeps version 1. A renamed or removed key, or a key whose meaning changes, takes version 2.

## Top-level keys

| key | type | holds |
|---|---|---|
| `schema` | string | `agentik.decisions.adrs/1` |
| `ok` | boolean | always true; a refusal prints nothing on stdout |
| `ledger` | string | the absolute path of the ledger file |
| `released` | string or null | the ledger's first `release` line as `decisions/log.jsonl:L`, L its 1-based line; null where the ledger was never released |
| `adrs` | array of objects | each ADR file in `decisions/`, or each one named, by number; drafts in `proposed/` and files in `archive/` are not among them |

## An ADR: `adrs[]`

| key | type | holds |
|---|---|---|
| `adr` | integer | its number |
| `title` | string | the front matter's `title` |
| `area` | string | the front matter's `area` |
| `status` | string | the status as the fold reads it: `accepted`, `superseded`, `rejected` or `imported`; a released ADR keeps the status its release line carries until an accepted ADR's `supersedes` names it |
| `in_force` | boolean | true for `accepted` and `imported`, else false |
| `date` | string | the front matter's `date`, `YYYY-MM-DD` |
| `supersedes` | array of integers | the ADRs its `supersedes` key names |
| `superseded_by` | integer or null | the accepted ADR whose `supersedes` names this one |

## Refusals

Each refusal exits 2, names its reason on stderr and prints nothing on stdout:

- the ledger's lint reports a problem; the line names the count and the first;
- a number named has no ADR file in `decisions/`, a draft's or one the archive alone holds among them;
- `--area` or `--full` is given beside `--json`;
- the ledger is format 1: `show --json reads a format-2 ledger; this one is format 1`.

## An example

The fixture of `tests/test_c0_adrs_json.py` (class `R1Read`), `show 3 11 --json`, the path shortened:

```json
{
  "schema": "agentik.decisions.adrs/1",
  "ok": true,
  "ledger": "/tmp/spoold/DECISIONS.md",
  "released": null,
  "adrs": [
    {
      "adr": 3,
      "title": "Dumps over TCP",
      "area": "Transport",
      "status": "superseded",
      "in_force": false,
      "date": "2027-01-03",
      "supersedes": [],
      "superseded_by": null
    },
    {
      "adr": 11,
      "title": "Queue bound reworded",
      "area": "Queue",
      "status": "accepted",
      "in_force": true,
      "date": "2027-01-11",
      "supersedes": [],
      "superseded_by": null
    }
  ]
}
```
