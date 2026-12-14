# DIAVIFIN - Backblaze B2 offsite backup recipe

**Disabled by default. Synthetic recipe only; NO-GO production.** This is an
optional transport, not a new database or an automatic migration. It reuses
AES-256-GCM archives from the existing 19-table pilot backup and native
PostgreSQL backup tools. No real data, credentials, buckets, retention rules,
subscriptions or billing settings are created or changed by the code.

## Operator setup

1. In Backblaze B2, create or select a dedicated private recipe bucket. Enable
   Object Lock and set a default retention of 7 days (the adapter accepts 1-30
   days, governance or compliance). The lock duration is an operator decision.
   Enabling Object Lock alone does not set a duration. Keep the bucket private.
2. Set account-level storage/transaction/download Caps & Alerts to stay within
   free usage. The 9,000,000,000-byte local ceiling is per bucket, not a billing
   guarantee: other buckets, API/download fees, concurrent writers, and B2
   metering are outside this guard. Use one exclusive uploader and dedicated
   scratch volume; do not write to the bucket from other tools concurrently.
3. Create a bucket-scoped key with no prefix restriction (all versions must be
   counted). Grant only necessary list/read/write and retention-read capabilities:
   listBuckets, readBuckets, readBucketRetentions, listFiles, readFiles,
   writeFiles, readFileRetentions as required by the S3 calls. Do not grant
   deleteFiles, bypassGovernance, writeBucketRetentions, or bucket admin rights.
   Use the provider's fine-grained key creation procedure if the UI preset
   grants more permissions. Never use a master key or publish application keys.
4. Copy `b2-backup.env.example` to a private 0600 configuration outside Git,
   set the actual bucket, region and scoped credentials there, and use existing
   independent archive and backup keys outside scratch and backup directories.
   Set DIAVIFIN_B2_ENABLED=1 only for synthetic recipe. Keep the real account
   configuration and secrets out of GitHub Actions and chat. No transfer of real
   records to foreign regions without the applicable organizational approval.
5. On a Linux host with Python and private encrypted scratch, install
   `python -m pip install -r backend/requirements-backup-b2.txt`. Use a compatible
   PostgreSQL client including pg_restore for native .pgdfb archives.

## Check and upload

Load the private environment using your service manager or shell. From the
project root run:

```sh
python -m backend.b2_backup check --recipe-only
python -m backend.b2_backup upload --recipe-only --archive /srv/diavifin-private/backups/synthetic.dfb --scratch /srv/diavifin-private/scratch
```

Generate the input first using `backend.backup_job create --recipe-only` (local
SQLite pilot), `backend.cloud_backup create --recipe-only` (19-table PostgreSQL
pilot), or `tools.v5_rc065_pg create --recipe-only` (native synthetic normalized
PostgreSQL, .pgdfb). The adapter authenticates the exact encrypted bytes before
upload. DFB is restored locally and verified against the 19-table schema; PGDFB
is decrypted and checked with pg_restore --list, not physically restored by this
adapter. The source must be synthetic; the operator attests this, encryption
alone cannot prove data classification. Only private .dfb/.pgdfb files up to
128 MiB are accepted. For larger data, review multipart limits and billing first.

The adapter counts every version, refuses unfinished multipart uploads, public
buckets and missing default retention, and alerts at 75% and 90%. It writes a
content-addressed object under `diavifin-recipe/v1/`, records the version, checks
active retention, downloads the exact version and verifies SHA-256. A repeated
identical archive is verified instead of uploaded again. No deletion, automatic
pruning, or overwrite is implemented. An uncertain transfer leaves the local
copy intact; rerun only after inspecting the bucket. Protect and retain the JSON
receipt privately. New upload receipts include the configured bucket and a
receipt schema. On a private operator-owned directory (0700), save the successful
upload JSON with file permissions 0600, for example:

```sh
umask 077
set -C  # POSIX shell: refuse overwriting an existing receipt
python -m backend.b2_backup upload --recipe-only --archive /srv/diavifin-private/backups/synthetic.dfb --scratch /srv/diavifin-private/scratch > /srv/diavifin-private/backups/upload-receipt.json
```

Check the exit status before using the receipt. Recover directly from it:

```sh
python -m backend.b2_backup recover --recipe-only --receipt /srv/diavifin-private/backups/upload-receipt.json --archive /srv/diavifin-private/backups/recovered.dfb --scratch /srv/diavifin-private/scratch
```

The reader rejects malformed, oversized, linked or non-private receipts,
duplicate JSON fields, a different bucket, inconsistent digest/size/type and
missing immutable version. It checks the receipt before contacting B2. A receipt
is not signed evidence: the encrypted archive still requires exact version,
SHA-256 and AES-GCM verification with the original keys. Do not mix receipt and
manual parameters. Older receipts remain usable through the explicit command:

```sh
python -m backend.b2_backup recover --recipe-only --key '<receipt.key>' --version-id '<receipt.version_id>' --size '<receipt.bytes>' --archive /srv/diavifin-private/backups/recovered.dfb --scratch /srv/diavifin-private/scratch
```

Replace the three placeholders with the values from the private upload receipt;
use the matching .dfb or .pgdfb suffix. The destination must be new and its
parent and scratch must be separate, operator-owned private directories. The
command only reads the selected version of a private bucket, checks the exact
length and content-addressed SHA-256, authenticates the AES-GCM archive using
the original local keys, and publishes only the encrypted file without
overwriting anything. It exercises an isolated SQLite restoration for .dfb;
for .pgdfb it checks the authenticated dump TOC, not physical PostgreSQL
restoration. For a physical restore use the existing native recipe tool and
a separate empty target. Do not restore over an active database. A recovery
does not require active object retention or spare upload capacity; the
specified immutable version must still exist. Download traffic may incur
provider charges.

## Verification and limitations

Run `python tests/test_b2_backup_recipe.py`. It performs real encrypted pilot
backup/restore, native encryption/authentication (TOC command simulated), and
S3 test-double checks including quota, privacy, corruption, retention,
idempotence and independent version-specific recovery (including rejection of
incorrect sizes, wrong versions, invalid ciphertext and existing destinations). It uses no cloud credentials or network. A real authenticated B2
readback remains mandatory. This transport does not certify the full normalized
catalogue, native roles/ACL, Cloudinary external objects, actual MPI recovery,
or production RPO/RTO. Those require separate reconciled backups and restore
proofs. The existing backup timer is unchanged; configure an offsite recipe job
on the selected host only after the manual check and readback pass. No automatic
scheduling or production activation is implied.

Official B2 references:
- https://www.backblaze.com/docs/cloud-storage-s3-compatible-api
- https://www.backblaze.com/docs/cloud-storage-s3-compatible-app-keys
- https://www.backblaze.com/docs/cloud-storage-object-lock
- https://www.backblaze.com/docs/cloud-storage-data-caps-and-alerts
