# 146 · Half the fleet crashed after a deploy because a truncated download of the release tarball was installed without checksum verification

## Problem
A pricing API runs on 10 servers. To deploy, an agent on each server
downloads `release.tar` from the internal artifact mirror, writes it over
the live copy and unpacks it, then restarts the service. During one deploy
the mirror was overloaded and dropped connections. On five servers the
download ended early, the agent saved the shorter file, and the unpack step
reported **no error**. Those five servers restarted without
`libpricing.so` and crash-looped; the load balancer sent all traffic to
the other half, which then ran at double load until someone noticed the
missing file and redeployed by hand.

In the tests the release has three files. A download cut right before the
last member's header (byte 7,168 of 30,720) unpacks "successfully" with
only `app.py` and `config.toml`, and with every other server getting a cut
download, **5 of 10** servers fail to start.

## Root cause
- Nothing checked that the bytes on disk were the bytes the build produced.
  An HTTP download that ends early is not always an error for the client
  (for example with no `Content-Length`, or a proxy that closes the stream).
- A tar archive is a sequence of records. If it is cut exactly at a member
  boundary the shorter file is still a valid archive; Python's `tarfile`
  (and many `tar` setups) unpack it without complaint.
- The download was written directly over the live artifact, so a bad
  download also destroyed the last good copy on that server.

## Solution
`verified_install`:
1. Downloads to a temporary file in the same directory (`.release.tar.<version>.partial`).
2. Compares its size, then its SHA-256, with the `ReleaseManifest` the build
   pipeline published (`version`, `sha256`, `size_bytes`).
3. On mismatch deletes the temp file and downloads again, up to 3 attempts.
4. Only a verified file is moved into place with `os.replace` (atomic on
   the same filesystem) and unpacked.
5. If no attempt verifies it raises `ArtifactVerificationError`, leaves the
   running release untouched and leaves no partial file behind, so the
   deploy stops loudly instead of starting a broken service.

With the same flaky mirror all 10 servers start; a same-size file with one
flipped byte is refused as well.

## Trade-offs
- A checksum only proves the file matches the manifest. If an attacker can
  change the manifest too, it proves nothing: sign the manifest (or the
  artifact) and verify the signature with a key the servers already hold.
- Hashing reads the file a second time. For multi-gigabyte artifacts, hash
  while downloading instead of afterwards.
- Retrying a broken mirror three times per server can add load during an
  incident; use backoff between attempts and a deploy-wide abort when many
  servers fail verification.
- Installing into a versioned directory and switching a `current` symlink
  gives instant rollback too; this example keeps one directory for brevity.

## Run
```bash
python -m unittest -v test_solution.py
```
