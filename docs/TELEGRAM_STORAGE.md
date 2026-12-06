# Telegram File Storage

Telegram is an optional backend scoped specifically to the platform `FileRecord` upload/download API (`/api/files`). The shared `STORAGE_BACKEND` remains `local`, `db`, or `s3` for StudySpace and other modules that use the shared storage adapter. This is intentional: StudySpace has a separate `SSFile` metadata and authorization contract and is not part of this feature. Existing `FileRecord` rows keep their backend recorded on each row.

## Environment

```dotenv
TELEGRAM_BOT_TOKEN=123456:replace-with-real-token
TELEGRAM_STORAGE_CHAT_ID=-1001234567890
TELEGRAM_STORAGE_ENABLED=true
TELEGRAM_API_BASE_URL=https://api.telegram.org
```

Telegram variables are server-side only. Do not place the bot token in frontend configuration, source control, or logs. `TELEGRAM_STORAGE_ENABLED=false` is a master-off switch. The owner can also disable the feature at runtime in Admin → Settings; turning it on in the panel still requires the environment master switch to be true. When enabled and correctly configured, new uploads through `/api/files` use Telegram. If the feature is disabled at runtime or its local configuration is invalid, new uploads continue through the existing configured local/db/s3 backend; Telegram network/API failures are reported rather than silently rerouted. The shared `STORAGE_BACKEND` is not changed and continues to serve StudySpace and other modules. Existing local/db/s3 records are not migrated.

## Create and configure the bot

1. Open Telegram and start a chat with **@BotFather**.
2. Run `/newbot`, follow the prompts, and copy the token into `TELEGRAM_BOT_TOKEN` on the server.
3. Create a **private group** dedicated to storage.
4. Add the bot to that group. Give it permission to send messages/documents; making it an administrator with only the required permissions is a straightforward setup.
5. Obtain the numeric group chat ID (normally a negative ID beginning with `-100`). One way is to add the bot, send a harmless group message, and inspect the bot's `getUpdates` response. Set that value as `TELEGRAM_STORAGE_CHAT_ID`.
6. Deploy the environment variables. Leave `STORAGE_BACKEND` on its existing local/db/s3 value; Telegram routing is scoped to the existing `/api/files` flow by `TELEGRAM_STORAGE_ENABLED`.

## Verify

1. Sign in as the platform owner and open Admin → Settings → Telegram Storage.
2. Confirm the environment, token, and group are configured.
3. Click **Test bot and group connection**. This checks both `getMe` and `getChat`; `getMe` alone is not treated as proof of group access.
4. Click **Test upload**. A small temporary text document is sent to the configured group and deletion is attempted afterward.
5. Upload a normal file through the existing file interface. The application stores Telegram identifiers and SHA-256 metadata, not the binary in `file_blobs`.
6. Download the file through its existing website file link. The service uses the saved `file_id`, verifies SHA-256, and streams from a temporary spool.

Automated tests mock the Telegram API and never send real files to Telegram.

## Limits

- The existing upload path reads up to `MAX_UPLOAD_MB + 1` bytes into memory before dispatch; this feature preserves that upload convention.
- Retrieval is streamed from a bounded-memory temporary spool. Files larger than the spool threshold may use temporary OS storage, which is closed and removed after the response; content is not kept permanently on the web server.
- HTTP Range requests are not implemented. The existing file download endpoint did not previously provide Range support.
- Telegram Bot API download limits and the configured application upload limit both apply.
- If Telegram accepts an upload but the database commit fails, the orphaned `message_id` and `chat_id` are logged for manual recovery; the request is not reported as successful.
- No real Telegram credentials or end-to-end live Telegram test were available during this implementation run.
