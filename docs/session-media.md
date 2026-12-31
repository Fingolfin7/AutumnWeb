# Session images and voice notes

To attach a screenshot, copy it and paste into the Note field when stopping a timer or editing a session. The image appears below the note for review and an optional caption. If the clipboard includes plain text, pasting inserts that text instead. You can also use **Add image**.

Stop a timer or edit a saved session. Text is optional. Add a still image and caption or record up to two minutes per clip on localhost or HTTPS. Review the recording before saving. Recording stops at the limit. The current recorder captures mono PCM and writes a WAV file. The API accepts canonical 16-bit little-endian PCM WAV with one or two channels, 8–48 kHz, and no extra chunks. It checks the sample count against the rate. Images must decode as still JPEG, PNG or WebP up to 20 megapixels. Each original is limited to 8 MiB, each session to eight originals, and each account to 128 MiB including detached originals.

Stopping saves the session first. Pending attachments stay in the browser's IndexedDB by account and session UUID. A draft link lets you retry after syncing. Review and save explicitly. The same request UUID and original can be retried after a lost response. Discard local drafts from the notice or editor. Device storage can be evicted and drafts do not travel with a backup. A recording in progress cannot survive a browser crash. Download a clip before leaving if storage fails.

## Operator controls

Sign in to `/admin/` as a superuser, open **Users**, and select an account. Under **Session media access**, check **Images** for uploads, **Audio** for stored recordings, or **Transcription** for explicit transcription requests. Save the user. Each option defaults to off. Other staff cannot view or edit these permissions in the admin.

Server operators can also use the management command. For example, on a local fictional account, run

    python manage.py session_media_access demo --images on --audio on
    python manage.py session_media_access demo --transcription off

Omitted switches retain their current values. Refresh the browser after granting permissions. Revocation prevents new writes or provider calls, while saved files remain readable, removable and exportable. Transcription additionally requires AI features and the account's own OpenAI API key. An account with transcription alone can explicitly choose transcript only. No account settings, archive, CLI import or MCP operation grants permissions.

With USE_S3 disabled, PRIVATE_MEDIA_ROOT defaults to .private-media outside the served media tree. Keep this directory private.

With USE_S3 enabled, set SESSION_MEDIA_BUCKET explicitly. You can use the same bucket name as AWS_STORAGE_BUCKET_NAME if the bucket is private and only the application can access session files. Session uploads use the `session-media/` prefix. If the existing bucket serves public files, use a separate private bucket with the same endpoint, region and credentials. Block public access and use TLS. Before switching buckets, copy any existing session files with their keys intact. Restart the app after changing the setting.

An unset SESSION_MEDIA_BUCKET disables image and audio storage. The editor warns accounts with upload permission. Transcript-only recording can still work. Browser requests use authenticated same-origin routes and never receive storage credentials or bucket URLs for session files. Originals may contain camera metadata. Thumbnails are generated on demand. No audio is fetched until Play.

Session deletion detaches originals for Undo. Restoring the same session UUID in that account reattaches them. Schedule the following operator command to purge files detached longer than a day. They remain until the command runs.

    python manage.py session_media_access --purge-detached

Direct removal deletes the attachment after database commit. Splitting moves originals with the note when the second half is selected. Choosing both copies text and leaves originals on the first half.

## Transcription and accounting

Audio only is the default when storage is allowed. Choosing both or transcript only and confirming sends that one recording to [OpenAI file transcription](https://developers.openai.com/api/docs/guides/speech-to-text). A later request is available in Edit session. Successful text appends to the latest note and becomes editable and searchable. Transcript only removes a saved clip after success. A failed keep-both request can leave both a stored clip and its retry draft. Retry reuses the clip. Transcribed means that text was appended at least once, even if subsequently edited.

Settings → AI groups existing Luna and other provider history, Insights token counts from retained replies and a separate audio ledger. A job is a distinct clip request UUID. Explicit retries add attempts. The SDK performs no automatic retries. A successful job is not billed again on replay. A lost provider response has unknown cost. An interrupted attempt can be retried after ten minutes. Estimates for returned responses use the [gpt-transcribe rate](https://developers.openai.com/api/docs/models/gpt-transcribe) of $0.0045 per minute as checked on 2026-12-29. They are not invoices. The ledger contains no audio, key or transcript. Insights session context uses notes, captions and metadata only.

## Clients and verification

Session resources include media metadata when present. POST multipart to /api/v2/sessions/{session_uuid}/media/ with file, request_id, optional caption and mode store, both or text. GET /api/v2/session-media/{media_id}/file/ for the original or add ?thumb=1 for a thumbnail. The JSON detail endpoint without file/ returns base64, accepts POST with keep_audio for explicit transcription and DELETE for removal. MCP exposes only explicit retrieval via get_session_media alongside normal session metadata. In the CLI use autumn media 123 or autumn media 123 --play in a browser signed into the same account.

Run python manage.py test core.test_session_media core.test_account_backup core.test_mcp. In frontend, run npm run e2e -- session-media.spec.ts with PYTHON pointing to the project interpreter. Set E2E_LONG_AUDIO=1 for a real-time test using a simulated microphone. All provider tests mock the client.
