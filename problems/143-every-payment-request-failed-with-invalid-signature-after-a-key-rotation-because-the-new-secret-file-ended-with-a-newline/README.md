# 143 · Every payment request failed with "invalid signature" after a routine key rotation, because the new secret file ended with a newline

## Problem
A checkout service signs every request to its payment provider with
HMAC-SHA256, using a merchant key mounted into the pods as a file from a
Kubernetes secret. During the quarterly key rotation an engineer generated
the new key in the provider's dashboard, ran `echo "$KEY" > payment-key`,
created the secret from that file and restarted the pods. Every charge then
failed with `401 invalid signature`. The team rolled back to the old key,
re-checked the new one character by character in the dashboard, tried again
and failed again. Card payments were down for about 40 minutes in total.

In the tests the same random key signs correctly when the file holds just
the key (status 200) and fails with **401** when the file holds the key
plus `\n`.

## Root cause
`echo` appends a newline. The service read the secret with
`path.read_text()` and used the whole string, so it signed with
`"<key>\n"`: a different HMAC key, and every signature was wrong. The old
secret had been created with `printf` (no newline), which is why the code
had always worked. Nothing failed at startup, and the error message from the
provider ("invalid signature") gave no hint, because the newline is
invisible in a terminal and in the provider's dashboard.

## Solution
- `load_key` strips trailing line endings (`\n`, `\r\n`) from the file. A
  key never legitimately ends with one, and editors and `echo` add them.
- `validate_key` then checks the documented format (64 hexadecimal
  characters, no whitespace) **at startup**, so a bad secret crashes the new
  pods during the rollout, where the deploy stops and the old pods keep
  serving, instead of failing every customer request.
- Error messages describe the problem ("has 40 characters, expected 64",
  "contains whitespace") and never include the secret. `fingerprint` gives
  a short SHA-256 prefix that is safe to log and compare with a fingerprint
  computed from the dashboard copy.

## Trade-offs
- Stripping only covers line endings. Spaces at the start or inside a key
  are rejected, not repaired, because silently changing a secret hides
  other copy-paste mistakes.
- Format validation only works when the provider documents a format; for
  opaque secrets a startup self-test call (for example a signed "ping"
  request, if the provider offers one) catches more.
- Creating secrets with `kubectl create secret --from-literal` or
  `printf '%s'` avoids the newline in the first place, but every person and
  script has to remember it; the loader protects against all of them.

## Run
```bash
python -m unittest -v test_solution.py
```
