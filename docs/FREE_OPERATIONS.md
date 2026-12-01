# Free hosting, health checks and encrypted backups

The project can stay on its existing free services. A sleeping web service is not an always-on payment processor. The health check and backup tools below improve visibility and recovery; they do not change the hosting plan or promise continuous availability.

## Daily health checks

The **Check published website** GitHub Actions workflow runs once daily at **07:17 UTC / 12:47 India time**, and can also be started from **Actions → Check published website → Run workflow**. It checks the frontend routes and JavaScript, PostgreSQL/API readiness, allowed browser origin, model readiness and the private model boundary. It creates no accounts, transactions or payments and requires no repository secrets.

Each run has a pass/fail summary. For notifications, the repository owner should enable GitHub Actions web/email notifications in their own GitHub notification settings; delivery has not been verified merely by committing this workflow. The project does not send its own email or post issues automatically. See [GitHub's workflow notification settings](https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs).

This daily check is deliberately not a keep-alive loop. It can miss an outage between runs, and scheduled GitHub jobs can be delayed. Public repositories can have schedules disabled after inactivity. Check the Actions page before a presentation and start a manual check if needed. See [GitHub's schedule behaviour](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

## Encrypted local database backups

The existing Neon recovery record and isolated restore result are in [POSTGRESQL.md](POSTGRESQL.md#backups-and-restore-drills). A local encrypted archive supplements that provider recovery window. It does not replace it or create a remote backup schedule.

Use the official PostgreSQL client tools compatible with the database server and the official [age encryption tool](https://github.com/FiloSottile/age#usage). Keep the backup directory, public recipient file, private identity file and PostgreSQL password file **outside the repository**. Keep the private identity separate from any shared backup destination; losing the key makes the backup unreadable. On Windows, restrict the NTFS directory permissions to the account running backups and authorised administrators. On Unix, the script requires password/identity files to have owner-only permissions.

Set native libpq variables through the local protected configuration:

- `PGHOST`, `PGPORT`, `PGDATABASE` and `PGUSER`: the intended database.
- `PGSSLMODE=require` or a stricter provider-supported TLS mode for remote connections.
- `PGPASSFILE`: an absolute path to the protected password file. Its format and escaping rules are in [PostgreSQL's password-file documentation](https://www.postgresql.org/docs/current/libpq-pgpass.html).

Do not put a connection URL or password in a shell command, script, GitHub secret-less workflow, screenshot or README. The backup tool uses the password file and removes `PGPASSWORD` and `DATABASE_URL` from its child-process environment.

From the project root, with `pg_dump`, `pg_restore` and `age` on PATH:

```text
python scripts/backup_postgresql.py create --output C:\PrivateBackups\fraud-2026-11-30.dump.age --recipients C:\PrivateKeys\backup-recipient.txt
python scripts/backup_postgresql.py verify --backup C:\PrivateBackups\fraud-2026-11-30.dump.age --identity C:\PrivateKeys\backup-identity.txt
```

The example paths must be replaced with existing, protected directories on the operator's device. Use a new filename for each backup; existing archives are never overwritten. `--age`, `create --pg-dump` and `verify --pg-restore` accept explicit executable paths when the tools are not on PATH. `--timeout` bounds the operation (default ten minutes).

The create command streams a PostgreSQL custom archive directly into age encryption. No plaintext dump is written. It checks both process exit codes, removes only a newly created incomplete output on failure, and prints a SHA-256 checksum of the encrypted file without database credentials. Copy only the encrypted archive to an approved private backup destination; this tool never uploads it to GitHub.

The verify command decrypts and decodes the **whole archive** into discarded SQL. It never connects to or changes a database and writes no plaintext dump. A successful result means the encrypted archive can be decoded, **not** that a full application restore has been tested. PostgreSQL's [`pg_dump`](https://www.postgresql.org/docs/current/app-pgdump.html) and [`pg_restore`](https://www.postgresql.org/docs/current/app-pgrestore.html) references explain the custom archive format and restore modes.

Complete a real restore drill in a separate empty database as described in [POSTGRESQL.md](POSTGRESQL.md#backup-and-restore-procedure), then check migrations, account access, ownership and saved records. Do not point a restore at production. Old backups also contain old session and recovery-code state, so a real cutover needs an authentication review.

## What remains configuration-dependent

- A scheduled encrypted backup needs an approved private destination, protected key/password files, matching PostgreSQL tools and a machine or service that runs the schedule. The script alone does not establish that schedule.
- GitHub notification delivery depends on the owner's notification settings; the daily workflow does not guarantee an immediate alert.
- The existing free hosting can sleep. Always-on capacity and stronger backup retention must be planned separately if real payments or uptime commitments become requirements. No paid plan is selected by this repository.

Run the backup tool tests with `python -m unittest discover -s scripts/tests -v`. These include real child-process streaming and failure/timeout checks, but unit fixtures do not certify a production backup. Record the timestamp and verification level when an actual archive is made.
