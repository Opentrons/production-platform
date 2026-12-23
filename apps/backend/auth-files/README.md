# Backend credentials

## Robot SSH key

The original manual-upload and robot-file APIs retain their existing
`ROBOT_KEY_PATH` configuration. Local default: `auth-files/robot_key`; Linux
server default: `~/robot_key` for the backend process account. The existing
`PRODUCTION_PLATFORM_ROBOT_KEY_PATH` override is unchanged.

Only **Aging Validation downloads and live monitoring** use these additional settings:

- Local debugging: `PRODUCTION_PLATFORM_AGING_LOCAL_ROBOT_KEY_PATH`; otherwise
  try `~/.ssh/robot_key`, `~/robot_key`, then `auth-files/robot_key`.
- Server: `PRODUCTION_PLATFORM_AGING_SERVER_ROBOT_KEY_PATH`; otherwise reuse
  the server's existing `ROBOT_KEY_PATH` without local-development fallbacks.

Put the local aging setting in `apps/backend/.env`, and server settings in
`/etc/production-platform.env`. Restart the backend after changes. These aging
settings do not change manual upload, robot browsing, or other SSH features.
Keep private keys at mode `600` and authorized on the target OT3; never commit
their contents. Deployment excludes local `.env` files and `auth-files`.

## Google credentials setup

Put `credentials.json` and `token.json` in this directory for user OAuth, or put
`service-account.json` here for unattended server-side Google API access. These
files are ignored by git. Server deployments read `/configs/service-account.json`
by default; override it with `PRODUCTION_PLATFORM_GOOGLE_SERVICE_ACCOUNT_PATH`.
Share the required Drive folders with the service account as Viewer.

Duro BOM and component reads use the REST API and its `apiToken` header. Put the raw API key in
`duro-api-key.txt` in this directory, or configure it in `apps/backend/.env`:

```dotenv
PRODUCTION_PLATFORM_DURO_API_KEY=...
```

The key file and `.env` file are ignored by git. The key file is read for each Duro request,
so it can be rotated without restarting the backend. Duro authentication is API Key only;
the backend does not start a browser or retain browser cookies. Override its location with
`PRODUCTION_PLATFORM_DURO_API_KEY_PATH`, or override the REST base URL with
`PRODUCTION_PLATFORM_DURO_BASE_URL`. The product catalog falls back to the legacy GraphQL
catalog query when the API key lacks Duro's REST product-search permission.

## Bridgefloods GPT token

The Bridge token module uses these git-ignored files in this directory:

- `bridgefloods.env`: Bridge access/refresh credentials and email settings.
- `bridgefloods_whitelist.csv`: enabled users, key matching, and reminder recipients.
- `bridge-gmail-token.json`: Gmail OAuth state used for reminders and administrator alerts.
- `bridge-main-balance-alert-state.json`: state retained from the standalone automation migration.

Keep every file at mode `600`. `bridgefloods.env` must contain a non-empty
`BRIDGEFLOODS_ACCESS_TOKEN` or `BRIDGEFLOODS_REFRESH_TOKEN`; variable names without values do
not configure the service. The application-level paths are set in `apps/backend/.env`.

## ECN scan notifications

Run the following from the repository root and select the ECN sending account:

```sh
PRODUCTION_PLATFORM_RUN_ENV=dev PYTHONPATH=apps/backend/src .venv/bin/python apps/backend/scripts/authorize_ecn_gmail.py
```

The script creates `apps/backend/auth-files/ecn-gmail-token.json` with mode
`600` and refuses to overwrite a previous grant. Keep it out of Git.
Manual and scheduled scans use the platform alert Gmail grant by default.
Set `PRODUCTION_PLATFORM_ECN_GMAIL_TOKEN_PATH` to an absolute path to use a
separate Gmail send grant, or set it to an empty string to disable delivery.
Restart the backend after changing the grant. The authorized account sends
one summary with the scan PDF to matched owners, copying Frank and Andy
unless already recipients. With no matched owners no email is sent. Viewing saved
results or downloading a report never sends mail.

The ECN directory and explicit delegate rules live in
`src/modules/ecn/people.py`. Unmatched names remain in the report and are
never used as destination addresses. Check the scan's delivery status before
repeating a scan; each new scan can send a new message.
