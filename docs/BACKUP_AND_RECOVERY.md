# Backup and recovery

Pilot targets are a 24-hour database recovery point and a four-hour recovery time. They require a restore drill before use as commitments. This topology uses nightly logical archives. It has no continuous WAL archiving, synchronous replica or point-in-time recovery.

## Automated backup

Use `deploy/backup.sh` with the supplied systemd service and timer. Put settings in `/etc/interview/backup.env` and backup credentials in a restricted rclone configuration. The timer runs daily at approximately 02:15 UTC and catches up after downtime. Install both files into the trusted systemd directory and enable the timer after approval. Run a first backup manually and check that the next scheduled job and freshness alert behave as expected.

The script uses the read-only backup role over a container-local socket, streams a PostgreSQL custom-format dump through age, and keeps only ciphertext in its temporary file. It uses an immutable timestamped object path and reads the stored ciphertext back to verify it byte-for-byte before updating the local freshness marker. The backup process holds a public age recipient only. Store the private key offline with a separately authorized restore role. The backup operation writes to a separate private bucket with a reviewed lifecycle. Authorize a starting 14-day retention window and set a policy for temporary drill copies. Test these policies on the target provider.

Private raw audio is short-lived and raw resumes are replaceable. This configuration keeps them in the private object service under its availability policy and does not create a second media archive. The database backup includes pointer metadata and derived candidate data. After restore, reconcile live object references against bucket availability and revoked or expired objects. If an approved future service level needs media copies, design their encryption, retention and erasure replay before turning replication on.

## Erasure journal

Set `ERASURE_JOURNAL_BUCKET` to its own private bucket. Keep journal objects for 30 days, with write-once retention for the same window. Confirm retention, blocked public access and server-side encryption before opening the service. Application credentials need conditional object creation. Recovery credentials need list and read. If the provider only offers combined permissions, restrict both credentials to the required buckets and validate that the bucket lock prevents replacement and deletion within the window. [R2 bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/) · [R2 conditional requests](https://developers.cloudflare.com/r2/api/s3/conditional-operations/)

Record the activation time in UTC, confirm a synthetic erasure reaches the journal, then create an initial covered archive. Candidate-initiated account, preparation data, resume, job, gap, interview and recording erasures record the operation, opaque identifiers and UTC cutoff before the database change. A failed journal write returns HTTP 503 `ERASURE_UNAVAILABLE` and rolls back the database change. If a write succeeded while the transaction failed, replay still honors the validated erasure intent. The journal is privacy-restricted even though it excludes user content and email addresses.

## Restore in isolation

1. Obtain incident approval. Keep the restored database off the public app and block workers, outbound mail and hosted providers. Start a new compatible PostgreSQL 17 instance with pgvector available. Validate the backup key and timestamp.
2. Download the selected ciphertext using read-only recovery credentials. Decrypt using the offline identity on the recovery workstation or pipe into the isolated database tools. Ensure only authorized operators can access files or process output.
3. Restore the archive to a new empty database. For example, on a Linux recovery runner with the PostgreSQL client and password provided via its protected credentials file:

   ```bash
   set -o pipefail
   age --decrypt -i /secure/restore-identity backup.dump.age |
     pg_restore --dbname=interview_restore --exit-on-error --no-owner --no-acl
   ```

   Run as a restore role able to create the required extension, or pre-create the extension with a privileged operator. Reapply the production migration and runtime grants before using the database. Check vector extension, schema version, row summaries, data integrity and known synthetic fixture results.
4. Point a recovery-only Django process at the isolated PostgreSQL server. Use `DATABASE_URL` and `ERASURE_RESTORE_DATABASE=interview_restore` in its protected environment, with the recovery journal credentials. Use the timestamp from the archive filename and the confirmed journal activation time, both in UTC.

   ```bash
   python manage.py replay_erasures --backup-stamp "$BACKUP_STAMP" \
     --journal-since "$JOURNAL_SINCE" --confirm-database interview_restore
   python manage.py replay_erasures --backup-stamp "$BACKUP_STAMP" \
     --journal-since "$JOURNAL_SINCE" --confirm-database interview_restore --apply
   ```

   The first command validates the retained entries without changing data. Replay checks coverage, accepts archives up to 14 days old, and applies owner-scoped erasures before clearing restored sessions, authentication tokens and pending authentication mail. It reads all retained entries so requests spanning the snapshot are included. If the journal is unavailable, malformed or incomplete, or its 20,000-entry safety limit is exceeded, keep the recovered database offline. Check the expected erasure counts, run retention cleanup, resolve pending blob deletions, and reconcile missing object references. Review pending jobs and keep hosted AI disabled until post-snapshot consumption is reconciled.
5. Only after validation and explicit approval, point a staged API at the recovered database. Run migration and permission checks, smoke-test with synthetic accounts, and then promote. Record archive ID, recovery timing, integrity evidence, missing data and approvals. Keep the prior database isolated according to incident and retention policy.

The `--recovery` production smoke exercises an encrypted archive, a disposable S3-compatible endpoint and post-snapshot account erasure using synthetic data. It uses a filesystem rclone target and a temporary key. Linux also exercises `deploy/backup.sh`. The production gate remains an approved rehearsal with actual offsite storage, key custody, retention, systemd scheduling and operator notification.
