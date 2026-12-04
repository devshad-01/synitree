# 08 — Mapping spec

Status: Structural validation (M1, `synitree/shared/mapping.py`) and execution (M2, `synitree/dataplane/mapping`) implemented; schema checks against connectors land with real connectors; reverse mappings are exercised in M4.

A sync pair's `mapping` says how a record on side A becomes a record on side B and back. It is data (JSON in `sync_pairs.mapping`), validated when the pair is saved, and executed by a pure function in `dataplane/mapping`. No user code runs inside Synitree.

## Goals

- Declarative and reviewable: a mapping can be read and diffed.
- Reversible where it needs to be: two-way pairs need A→B and B→A, and Synitree checks that each mapped field round-trips.
- Total: every input either maps or fails validation with a precise error. Nothing is silently dropped.
- Canonical form: mapping produces the **canonical record** used for hashing, loop detection and three-way merge ([05-sync-semantics.md](05-sync-semantics.md)).

## Shape

```json
{
  "version": 1,
  "fields": [
    {"a": "title",        "b": "subject"},
    {"a": "body",         "b": "description", "transform": "markdown_to_text", "direction": "a_to_b"},
    {"a": "state",        "b": "status",      "values": {"open": "New", "closed": "Done"}},
    {"a": "labels",       "b": "tags",        "transform": "list_of_names"},
    {"a": "assignee",     "b": "assigned_to", "lookup": "users"},
    {"a": "due_date",     "b": "due_date",    "transform": "date"}
  ],
  "lookups": {
    "users": {"by": "email"}
  },
  "defaults": {"b": {"project": 42}},
  "required": {"b": ["subject", "project"]}
}
```

| Key | Meaning |
|---|---|
| `fields[].a`, `.b` | Field paths on each side; dotted paths reach into nested objects (`fields.priority`) |
| `canonical` | Optional canonical name; defaults to `a`. Canonical names are the keys of the canonical record |
| `direction` | `both` (default), `a_to_b`, `b_to_a` |
| `transform` | A named, built-in, pure transform (table below) |
| `values` | A value table. Must be a bijection for `both`; unmapped values fail with `ValidationFailedError` unless `"else"` is given |
| `lookup` | Resolve a reference through a lookup table (e.g. users matched by email), cached per run |
| `defaults` | Constant values written to one side when creating |
| `required` | Fields that must be present after mapping; otherwise the change is dead-lettered with a permanent error |

## Built-in transforms

| Name | A → B | Reversible |
|---|---|---|
| `identity` | unchanged | yes |
| `string`, `int`, `float`, `bool` | coercion with strict parsing | yes |
| `date`, `datetime_utc` | ISO-8601 parsing, normalised to UTC | yes |
| `trim`, `lower` | string normalisation | no (one-way or canonical-only) |
| `list_of_names` | `[{"name": "bug"}]` ↔ `["bug"]` | yes |
| `markdown_to_text` | strips markup | no |
| `join:<sep>` / `split:<sep>` | list ↔ delimited string | yes |

Transforms are registered in a dict of pure functions with declared input/output types and a reversibility flag. Adding one is a code change with tests; mappings can only reference names that exist.

CEL expressions for computed fields are a possible later extension ([14-roadmap.md](14-roadmap.md)). They would be sandboxed and side-effect free; arbitrary Python is out of scope by design.

## Validation at save time

**Implemented now (structure).** Every create or update, including a direction change on its own, parses the mapping with `parse_mapping(raw, pair_direction)` and collects every issue before failing: unknown keys, path syntax, known transforms, reversibility of fields that flow both ways, one-to-one value tables, `else` only on one-way fields, field directions that don't contradict the pair's, defined lookups, duplicate canonical names and destinations, and required fields that are mapped or defaulted. The parser lives in the shared kernel because it is the contract between the control plane (validation) and the data plane (execution).

**With connectors (M2),** the mapping is also checked against both connectors' `EntitySchema` ([07-connector-sdk.md](07-connector-sdk.md)):

1. Every path exists on its side, and its type is compatible with the transform.
2. `both` fields use reversible transforms and bijective value tables.
3. No two fields write the same destination path.
4. Required destination fields are mapped or defaulted.
5. Round trip: for generated sample values, `b_to_a(a_to_b(x)) == x` on every `both` field (Hypothesis-backed in tests, a fixed sample set at save time).

Failures return 422 with a `validation_failed` problem listing each error and its JSON pointer.

## Execution

```python
def to_canonical(side, fields, spec, pair_direction, lookups=None) -> JSONObject: ...
def from_canonical(
    side, canonical, spec, pair_direction, *, creating, lookups=None
) -> JSONObject: ...
```

Both are pure functions: no I/O, with lookup tables resolved before the call and passed in. That keeps the planner deterministic and lets the mapping layer be unit-tested and property-tested without a database.

**The canonical record holds each field's A-side value** under its canonical name:

| Operation | What happens |
|---|---|
| Read A | Copy each field's value |
| Read B | Run the transform backwards, then the inverted value table, then the inverted lookup |
| Write B | Lookup, value table, then the transform forwards |
| Write A | Copy |

- Only fields that flow **from** a side are read from it, so a one-way `a_to_b` field never picks up B's value.
- A field absent from the source is absent from the canonical record; a field set to `null` stays `null`. Only present fields are written.
- Dotted paths read and build nested objects (`milestone.title`).
- `defaults` apply only when creating; `required` is checked after mapping on create. Any unmappable value raises `TransformError`, which names the field and is permanent: the same value fails the same way on retry, so the delivery engine dead-letters it.

A test asserts that the executor implements exactly the transforms the validator accepts, with the same reversibility. Property tests check `backward(forward(x)) == x` for every reversible transform on canonical inputs, and that any identity mapping round-trips through B. `join:` rejects empty items, because `[]` and `[""]` would both join to `""`.

The canonical record is serialised as canonical JSON (sorted keys, compact separators, UTF-8, integral floats as integers, NaN and infinity rejected) and hashed with SHA-256, so equal content hashes equally across processes and versions.

## Versioning

`version` is the schema version of the mapping format itself. A breaking change to the format introduces `version: 2` with an automatic upgrader; stored mappings are migrated lazily on read and rewritten on the next update.
