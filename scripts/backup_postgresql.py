"""Create or validate encrypted PostgreSQL archives without plaintext dump files."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import time


REPOSITORY = Path(__file__).resolve().parents[1]


class BackupError(Exception):
    """Only fixed, credential-free messages may cross this boundary."""


def external_path(value, *, existing=False, private=False):
    path = Path(value)
    if not path.is_absolute():
        raise BackupError("Use an absolute path outside the repository.")
    resolved = path.resolve()
    if resolved.is_relative_to(REPOSITORY):
        raise BackupError("Backups and key files must stay outside the repository.")
    if existing and not resolved.is_file():
        raise BackupError("A required local file is missing.")
    if private and os.name != "nt" and resolved.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise BackupError("The credential file must be accessible only to its owner.")
    return resolved


def executable(value):
    found = shutil.which(value)
    if not found:
        raise BackupError("A required PostgreSQL or age executable is unavailable.")
    return found


def connection_environment(source=None):
    env = dict(os.environ if source is None else source)
    if any(not env.get(name, "").strip() for name in ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSFILE")):
        raise BackupError("Configure PGHOST, PGDATABASE, PGUSER and a protected PGPASSFILE.")
    external_path(env["PGPASSFILE"], existing=True, private=True)
    if env["PGHOST"] not in {"localhost", "127.0.0.1", "::1"} and env.get("PGSSLMODE") not in {"require", "verify-ca", "verify-full"}:
        raise BackupError("Remote PostgreSQL backups require TLS.")
    try:
        if not 1 <= int(env.get("PGCONNECT_TIMEOUT", "10")) <= 60:
            raise ValueError
    except ValueError:
        raise BackupError("PGCONNECT_TIMEOUT must be between 1 and 60 seconds.") from None
    env["PGCONNECT_TIMEOUT"] = env.get("PGCONNECT_TIMEOUT", "10")
    # The protected file is the sole password source. Neither URL nor password is
    # placed in process arguments, console output, or archive metadata.
    env.pop("PGPASSWORD", None)
    env.pop("DATABASE_URL", None)
    return env


def pipeline(producer_command, consumer_command, *, env, output, timeout):
    """Bound both processes and check both exit codes; never relay stderr."""
    producer = consumer = None
    deadline = time.monotonic() + timeout
    try:
        producer = subprocess.Popen(producer_command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    stdin=subprocess.DEVNULL, env=env)
        consumer = subprocess.Popen(consumer_command, stdin=producer.stdout, stdout=output,
                                    stderr=subprocess.DEVNULL, env=env)
        producer.stdout.close()
        consumer_code = consumer.wait(timeout=max(0.01, deadline - time.monotonic()))
        producer_code = producer.wait(timeout=max(0.01, deadline - time.monotonic()))
        if producer_code or consumer_code:
            raise BackupError("Archive operation failed; verify credentials, tool versions, key files and database access.")
    except subprocess.TimeoutExpired:
        raise BackupError("Archive operation exceeded its time limit.") from None
    except OSError:
        raise BackupError("Archive tools could not start or write the destination.") from None
    finally:
        for process in (consumer, producer):
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
        if producer is not None and producer.stdout is not None:
            producer.stdout.close()


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def create_backup(output, recipients, *, pg_dump="pg_dump", age="age", timeout=600, environ=None):
    output = external_path(output)
    recipients = external_path(recipients, existing=True)
    if not str(output).endswith(".dump.age") or not output.parent.is_dir():
        raise BackupError("Use a .dump.age filename in an existing protected backup directory.")
    if output.exists():
        raise BackupError("The backup already exists; choose a new filename.")
    env = connection_environment(environ)
    dump_command = [executable(pg_dump), "--format=custom", "--no-owner", "--no-acl", "--no-password"]
    encrypt_command = [executable(age), "--encrypt", "--recipients-file", str(recipients)]
    created = False
    try:
        # O_EXCL also protects against a same-name writer racing the existence check.
        descriptor = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        created = True
        with os.fdopen(descriptor, "wb") as handle:
            pipeline(dump_command, encrypt_command, env=env, output=handle, timeout=timeout)
            handle.flush()
            os.fsync(handle.fileno())
        if output.stat().st_size < 100:
            raise BackupError("The encrypted archive is unexpectedly small.")
        return {"status": "created", "encrypted": True, "bytes": output.stat().st_size,
                "sha256": checksum(output), "databaseRestored": False}
    except (OSError, BackupError):
        if created:
            # Remove only the exact, newly created failed output, never old backups.
            output.unlink(missing_ok=True)
        raise BackupError("Encrypted backup could not be completed; no existing backup was replaced.") from None


def verify_backup(backup, identity, *, pg_restore="pg_restore", age="age", timeout=600):
    backup = external_path(backup, existing=True)
    identity = external_path(identity, existing=True, private=True)
    decrypt_command = [executable(age), "--decrypt", "--identity", str(identity), str(backup)]
    # Decode the FULL archive into SQL and discard it. --list alone reads only
    # the table of contents and does not establish that all data can be decoded.
    # With --file and no --dbname, pg_restore never connects to a database.
    decode_command = [executable(pg_restore), "--no-owner", "--no-acl", "--file=-"]
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("PG") and key != "DATABASE_URL"}
    pipeline(decrypt_command, decode_command, env=env, output=subprocess.DEVNULL, timeout=timeout)
    return {"status": "archive_verified", "encrypted": True, "sha256": checksum(backup),
            "databaseRestored": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, choices=range(5, 3601), default=600, metavar="5..3600")
    parser.add_argument("--age", default="age", help="Path to the official age executable")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="Stream pg_dump into encrypted storage")
    create.add_argument("--output", required=True)
    create.add_argument("--recipients", required=True, help="File containing the public age recipient")
    create.add_argument("--pg-dump", default="pg_dump")
    verify = commands.add_parser("verify", help="Decrypt and decode all archive data without restoring a database")
    verify.add_argument("--backup", required=True)
    verify.add_argument("--identity", required=True, help="Protected age identity file")
    verify.add_argument("--pg-restore", default="pg_restore")
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            result = create_backup(args.output, args.recipients, pg_dump=args.pg_dump, age=args.age, timeout=args.timeout)
        else:
            result = verify_backup(args.backup, args.identity, pg_restore=args.pg_restore, age=args.age, timeout=args.timeout)
        print(json.dumps(result))
        return 0
    except (BackupError, OSError):
        print("FAIL: Backup operation did not complete. Check protected local configuration and tool versions; no credentials were printed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
