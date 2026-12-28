# Files setup (Cloudflare R2)

Lets people attach images, PDFs, Word, Excel, PowerPoint and CSV files in chats and on Telegram, and lets Jarvis make Word, Excel, PowerPoint and PDF files. Files stay off until this is done.

## 1. Make the bucket

1. In the Cloudflare dashboard, open **R2 object storage**. Turn R2 on if it asks (it wants a payment method).
2. **Create bucket**:
   - Name: `jarvis-files`
   - Location: **Asia-Pacific (APAC)**. This can't be changed later.
   - Storage class: **Standard**
3. Leave **Public access** off: no `r2.dev` address and no custom domain. Jarvis makes a private link each time, and R2 doesn't accept those links on a custom domain.

## 2. Let the web app upload to it

In the bucket: **Settings**, **CORS policy**, **Add**, the **JSON** tab. Replace what is there with:

```json
[
  {
    "AllowedOrigins": ["https://sidekickpro.online"],
    "AllowedMethods": ["PUT"],
    "AllowedHeaders": ["Content-Type", "Content-Disposition"],
    "MaxAgeSeconds": 3600
  }
]
```

No `/` at the end of the address. If people also use `https://www.sidekickpro.online`, add it to the list. Changes can take 30 seconds.

## 3. Make a key

1. On the R2 **Overview** page, next to **API Tokens** under Account Details, choose **Manage**.
2. **Create Account API token**:
   - Permissions: **Object Read & Write**
   - Buckets: only `jarvis-files`
   - TTL: forever
3. Copy the **Access Key ID** and the **Secret Access Key**. The secret is shown once. Don't paste it in a chat or commit it.

## 4. Tell the server

In `/opt/jarvis/.env`:

```
FILE_STORAGE=r2
R2_ENDPOINT=https://<your account id>.r2.cloudflarestorage.com
R2_ACCESS_KEY_ID=<from step 3>
R2_SECRET_ACCESS_KEY=<from step 3>
R2_BUCKET=jarvis-files
```

The account id is on the R2 Overview page. Then restart:

```bash
/opt/jarvis/repo/infra/production/deploy.sh restart
```

## 5. Check it

1. Open a chat. There is a paperclip beside the message box. If not, look for `files are off` in the API's log.
2. Attach a PDF and ask about it. If the upload fails at once, the CORS address in step 2 is wrong.
3. Open it from the message, then delete it in **Files**. It should disappear from the bucket too.
4. Send the Telegram bot a photo with a question.

## Try it without a bucket

In your local `.env`, set `FILE_STORAGE=local`. Files go in `/tmp/jarvis-files` (`FILES_LOCAL_DIR`), and the browser reaches them at `FILES_LOCAL_URL`. Never use `local` on a real server.

## Limits

In `python/jarvis_ai/billing/plans.py`:

| | Free | Own key | Pro |
|---|---|---|---|
| Largest file | 10 MB | 25 MB | 50 MB |
| Total space | 200 MB | 2 GB | 10 GB |
| Pages one message may bring to the AI | 20 | 100 | 50 |

- An image counts as one page. Pages limit the AI cost, so an Own key user whose key is off gets the Free number.
- 5 files in one message. Telegram only lets bots download files up to 20 MB.
- A chat's files are sent to the AI again with each later question, newest first, until the pages run out.

## Cost

R2's free tier covers 10 GB of storage. Past that, storage costs from $0.015 per GB a month, going up to $0.0185 on 1 January 2027 (15 March 2027 for accounts already paying). Downloads are free. One Pro user who fills 10 GB costs about $0.19 a month.

## How files are kept safe

- The bucket is private. Every link is made for one file, after checking who owns it, and stops working in 10 minutes.
- A file is identified by its contents, not its name. PDFs and Office files are opened in a separate process with limits on time and memory, and without our keys.
- What a file says is passed to the AI as information, not instructions.
- Uploads that never finish are removed after an hour, and files attached but never sent after a day.
