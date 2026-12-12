# 105 · Release 1.10 was deployed as 1.1 and Norway vanished from the rollout: the config loader guessed types

## Problem
A retailer deploys its checkout service with a small in-house tool that reads
one `key: value` file per environment. For the Nordic launch an engineer
wrote:

```
release: 1.10
country: NO
billing_account: 012345
```

The deploy pipeline pulled image tag `1.1`, a six-month-old build without the
new VAT rules, and the rollout to Norway silently did nothing: the region
filter compared `"NO"` against `False`. Cloud costs for the launch were also
booked to the wrong account. Orders in Sweden and Denmark were taxed with old
rules for two hours before someone noticed the running image tag.

## Root cause
The loader copied YAML 1.1's *implicit typing*: an unquoted value that looks
like a number or boolean is converted to one. Running `naive_load` on the file
above gives:

| Key | Written | Loaded as |
|---|---|---|
| `release` | `1.10` | float `1.1` |
| `country` | `NO` | `False` (`no`, `off`, `n` are all false words) |
| `billing_account` | `012345` | `5349` (leading zero means octal) |

The value's shape decided its type, not the meaning of the key. Nothing
failed, so the wrong values flowed straight into the deploy. This is not a
typo or a missing key (026): every key was spelled correctly and present.

## Solution
`solution.py` separates reading from typing:

1. **`load_with_schema`** keeps every value as the exact text written (minus
   surrounding quotes). A schema declares each key as `string`, `int` or
   `bool`, and only those keys are converted. `release`, `country` and
   `billing_account` are strings, so they stay `"1.10"`, `"NO"` and `"012345"`.
2. **`convert_int`** accepts only plain decimal integers whose text survives a
   round trip: `012`, `12.0` and `1e3` are rejected instead of being guessed.
   **`convert_bool`** accepts `true/false/yes/no/on/off` only for keys declared
   as `bool`.
3. Unknown, duplicate and missing keys raise `ConfigError`, so the deploy stops
   before anything runs.
4. **`find_type_guessing_changes`** lints existing files: for the file above
   it reports `release`, `country`, `billing_account` and `canary: off`, the
   four values the naive loader changes, so a team can find risky files
   before switching loaders.

## Trade-offs
- Every key needs a schema entry. That is extra work, but it is also the only
  place that can know `release` is a label and `replicas` is a number.
- Quoting values (`release: "1.10"`) also works and is what YAML style guides
  recommend, but it relies on everyone remembering, every time.
- YAML 1.2's core schema (used by newer parsers) drops `yes/no/on/off` as
  booleans and the leading-zero octal rule, but still reads `1.10` as a float
  and `012345` as the integer 12345, so a schema is still needed. Real YAML libraries usually offer a "load everything as
  strings" mode that can be combined with schema validation like this.
- Strict ints reject `012`; if a team really means a number with leading
  zeros, the key should be declared a string.

## Run
```bash
python -m unittest -v test_solution.py
```
