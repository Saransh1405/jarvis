# Saved logins and API keys

Users save these on the **Logins** page. Bots use them and never see them.

## Turn it on

It needs `VAULT_ENCRYPTION_KEY`. The live server makes its own the next time `deploy.sh` deploys or restarts, if it has none. The deploy that first brings in this version still runs the old script, so the key comes with the one after it. Until then the Logins page says that saving logins isn't set up. Elsewhere:

```bash
openssl rand -base64 32 | tr '+/' '-_'
```

**Keep a copy outside the server.** Without the key, nobody can open the saved logins, and everyone has to enter theirs again. The database backups don't hold it.

To change it, put the new key first, then a comma, then the old one. New and changed entries use the first key. The old key can go once every entry has been saved again.

Sign-ins also need the browser (`docs/Browser_Setup.md`). API keys work without it.

## Security review (30 December 2026)

| What could go wrong | What stops it |
|---|---|
| Someone reads the database or a backup | Usernames, passwords and keys are sealed with AES-256-GCM. The key is only in the server's `.env`. Names and websites are readable |
| Someone changes a row, to send a password to their own site | The seal covers the user, website and way of sending. A changed row doesn't open |
| Someone gets into a Jarvis account | No page or API shows a password again. Changing the website needs the password typed again |
| A web page or email tricks the bot | The bot can only name a login, never read it. It is filled in only on its own website: same host (www aside), https, in the main page and the frame. A form that posts to another website is refused |
| A look-alike or sub-site | The host must match exactly. `accounts.example.com` needs its own entry |
| The page shows the password again | Everything the task reads, its log and approval cards have it taken out, also as it looks in an address, JSON or HTML |
| Steel's logs. They [can hold typed text](https://steel.dev/docs/observability/recordings), even with recording off | The page makes a one-time RSA key, and the password is sent locked with it. Only the page can open it |
| A wrong password locks the account | One attempt per sign-in, two per task |
| An API key goes to the wrong place | Only to its own host, over https, to a public address that was checked. Redirects are not followed. The key is taken out of answers and never logged |
| A bot uses what it shouldn't | The user picks the bots for each entry. Signing in asks first unless that bot may do it by itself. `api_send` always asks |

## What it can't protect against

- **Someone who controls the server** has the key and the database, so they can open everything.
- **The website itself** gets the password, as with any sign-in.
- **After a sign-in**, the bot is signed in and can do what the site allows. Buttons that send, buy or change something still ask. The saved browser stays signed in until the user signs out on the Browser page.
- **A page that shows the password changed**, such as backwards or one letter per line. Only a website that already has the password could do that.
- **`api_get`** only reads by convention. A badly made service may change something on a read.

Codes, passkeys, "are you human" checks and sign-ins through Google or Apple are still done by the user.
