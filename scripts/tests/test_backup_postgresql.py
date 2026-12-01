import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("backup_postgresql", Path(__file__).resolve().parents[1] / "backup_postgresql.py")
backup = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = backup
spec.loader.exec_module(backup)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.credentials = self.root / "pgpass.conf"
        self.credentials.write_text("localhost:5432:example:user:private-value\n")
        self.credentials.chmod(0o600)
        self.recipients = self.root / "recipients.txt"
        self.recipients.write_text("public-key-test-fixture\n")
        self.env = {"PGHOST": "localhost", "PGDATABASE": "example", "PGUSER": "user",
                    "PGPASSFILE": str(self.credentials), "PGPASSWORD": "do-not-forward", "DATABASE_URL": "do-not-forward"}

    def test_paths_reject_repository_relative_missing_and_escape_targets(self):
        for value in ("backup.dump.age", str(backup.REPOSITORY / "secret.dump.age")):
            with self.assertRaises(backup.BackupError):
                backup.external_path(value)
        with self.assertRaises(backup.BackupError):
            backup.external_path(str(self.root / "missing.key"), existing=True)
        self.assertEqual(backup.external_path(str(self.credentials), existing=True), self.credentials)

    def test_remote_connections_require_tls_and_protected_password_file(self):
        self.env["PGHOST"] = "database.example.invalid"
        with self.assertRaisesRegex(backup.BackupError, "TLS"):
            backup.connection_environment(self.env)
        self.env["PGSSLMODE"] = "verify-full"
        result = backup.connection_environment(self.env)
        self.assertNotIn("PGPASSWORD", result)
        self.assertNotIn("DATABASE_URL", result)
        self.assertEqual(result["PGCONNECT_TIMEOUT"], "10")
        self.env["PGCONNECT_TIMEOUT"] = "bad-secret"
        with self.assertRaises(backup.BackupError) as error:
            backup.connection_environment(self.env)
        self.assertNotIn("bad-secret", str(error.exception))

    @unittest.skipIf(os.name == "nt", "Windows requires a protected NTFS directory; Unix modes do not enforce Windows ACLs")
    def test_unix_password_file_must_not_be_group_or_world_readable(self):
        self.credentials.chmod(0o644)
        with self.assertRaisesRegex(backup.BackupError, "owner"):
            backup.connection_environment(self.env)

    def test_backup_streams_to_age_and_reports_ciphertext_hash(self):
        target = self.root / "fresh.dump.age"
        calls = []
        def pipe(producer, consumer, **kwargs):
            calls.append((producer, consumer, kwargs["env"]))
            kwargs["output"].write(b"encrypted-fixture" * 20)
        with patch.object(backup, "executable", side_effect=lambda value: value), patch.object(backup, "pipeline", side_effect=pipe):
            result = backup.create_backup(str(target), str(self.recipients), environ=self.env)
        self.assertEqual(result["sha256"], backup.checksum(target))
        self.assertFalse(result["databaseRestored"])
        self.assertEqual(calls[0][0], ["pg_dump", "--format=custom", "--no-owner", "--no-acl", "--no-password"])
        self.assertEqual(calls[0][1], ["age", "--encrypt", "--recipients-file", str(self.recipients)])
        self.assertNotIn("PGPASSWORD", calls[0][2])
        self.assertNotIn("private-value", str(calls))

    def test_existing_archive_is_never_overwritten(self):
        target = self.root / "existing.dump.age"
        target.write_bytes(b"preserve-this")
        with self.assertRaisesRegex(backup.BackupError, "already exists"):
            backup.create_backup(str(target), str(self.recipients), environ=self.env)
        self.assertEqual(target.read_bytes(), b"preserve-this")

    def test_failure_removes_only_new_partial_output_and_keeps_old_backup(self):
        target = self.root / "failed.dump.age"
        old = self.root / "old.dump.age"
        old.write_bytes(b"preserve")
        def fail(*args, **kwargs):
            kwargs["output"].write(b"partial")
            raise backup.BackupError("tool diagnostic with secret")
        with patch.object(backup, "executable", side_effect=lambda value: value), patch.object(backup, "pipeline", side_effect=fail):
            with self.assertRaises(backup.BackupError) as error:
                backup.create_backup(str(target), str(self.recipients), environ=self.env)
        self.assertFalse(target.exists())
        self.assertEqual(old.read_bytes(), b"preserve")
        self.assertNotIn("secret", str(error.exception))

    def test_verify_decodes_full_archive_without_database_connection_or_plaintext_output(self):
        target = self.root / "saved.dump.age"
        target.write_bytes(b"encrypted-test-fixture")
        with patch.object(backup, "executable", side_effect=lambda value: value), patch.object(backup, "pipeline") as pipe:
            result = backup.verify_backup(str(target), str(self.credentials))
        producer, consumer = pipe.call_args.args
        self.assertEqual(producer, ["age", "--decrypt", "--identity", str(self.credentials), str(target)])
        self.assertEqual(consumer, ["pg_restore", "--no-owner", "--no-acl", "--file=-"])
        self.assertEqual(pipe.call_args.kwargs["output"], subprocess.DEVNULL)
        self.assertFalse(any(key.startswith("PG") for key in pipe.call_args.kwargs["env"]))
        self.assertFalse(result["databaseRestored"])

    def test_pipeline_checks_producer_failure_even_when_consumer_succeeds(self):
        with self.assertRaises(backup.BackupError):
            backup.pipeline([sys.executable, "-c", "import sys;sys.exit(2)"],
                            [sys.executable, "-c", "import sys;sys.stdin.buffer.read()"],
                            env=os.environ.copy(), output=subprocess.DEVNULL, timeout=5)

    def test_pipeline_streams_binary_data_and_times_out(self):
        output = self.root / "test-result"
        with output.open("wb") as handle:
            backup.pipeline([sys.executable, "-c", "import sys;sys.stdout.buffer.write(bytes(range(256))*8)"],
                            [sys.executable, "-c", "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read())"],
                            env=os.environ.copy(), output=handle, timeout=5)
        self.assertEqual(output.read_bytes(), bytes(range(256)) * 8)
        with self.assertRaisesRegex(backup.BackupError, "time limit"):
            backup.pipeline([sys.executable, "-c", "import time;time.sleep(5)"],
                            [sys.executable, "-c", "import sys;sys.stdin.buffer.read()"],
                            env=os.environ.copy(), output=subprocess.DEVNULL, timeout=0.05)


if __name__ == "__main__":
    unittest.main()
