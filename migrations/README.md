# Migrations

Schema changes that are safe to repeat ship in `app/database.py` (`_run_migrations`)
and run on startup. They are idempotent (`IF NOT EXISTS`).

Data migrations that rewrite secrets are **not** run on startup and are **not**
applied by this repository's tests. Run them yourself, against a backup, after
`QUICKLY_ENCRYPTION_KEY` is set.

## 2026-11-27 — encrypt secrets at rest

`QUICKLY_MODE=production` refuses to boot without `QUICKLY_ENCRYPTION_KEY`.
New writes of these columns go through Fernet (`app.security.EncryptedText`):

- `gmail_account.access_token`, `gmail_account.refresh_token`
- `office365_account.access_token`, `office365_account.refresh_token`
- `app_user.notif_access_token`, `app_user.notif_refresh_token`
- `app_setting.value` (settings, including push tokens). The row
  `quickly_encryption_key` stays plaintext so the process can unlock the
  other rows on the next boot. Prefer setting `QUICKLY_ENCRYPTION_KEY` in the
  environment; production refuses to start without it.
- SMTP/IMAP passwords were already encrypted the same way

Rows written before the key existed stay readable: decryption of a non-Fernet
value returns the original text. They remain plaintext on disk until you run:

```bash
QUICKLY_ENCRYPTION_KEY='...' DATABASE_URL='...' \
  python migrations/20261127_encrypt_secrets_at_rest.py --apply
```

Do this after the key is in the environment and before you treat backups as
sealed. Take a database backup first. The script rewrites each plaintext
secret in place; it does not print secret values. Re-running it is safe:
values that already start with the Fernet prefix are left alone.

`direct_send_event` (manual/test send quotas) is created by startup migration
on PostgreSQL and by `create_all` everywhere else. No separate step.
