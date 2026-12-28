# GitHub

Bots can read repositories, issues and pull requests, and post reviews, comments and issues after the user says yes.

## Set it up (once per server)

1. On GitHub, open **Settings → Developer settings → GitHub Apps → New GitHub App**.
2. Give it a name and your web address. The name becomes the end of its address, `github.com/apps/<slug>`.
3. **Callback URL**, exactly: `http://localhost:5173/apps/github`. On the live server, use your own address with `/apps/github`. It must be `WEB_APP_URL` followed by `/apps/github`.
4. Keep **Expire user authorization tokens** on. Leave **Request user authorization (OAuth) during installation** off: sign-in must start in Jarvis.
5. Under **Webhook**, untick **Active**. You can turn it on later, see below.
6. Under **Repository permissions**, choose:
   - **Contents**: Read-only
   - **Issues**: Read and write
   - **Pull requests**: Read and write
   - **Checks** and **Commit statuses**: Read-only
7. Under **Where can this GitHub App be installed?**, choose **Any account** if other people will use it.
8. Create it, then press **Generate a new client secret**.
9. Put the values in the repo-root `.env` (on the live server, its own env file):

   ```
   GITHUB_CLIENT_ID=...        # the client ID, not the app ID
   GITHUB_CLIENT_SECRET=...
   WEB_APP_URL=http://localhost:5173
   GITHUB_APP_SLUG=...         # from github.com/apps/<slug>
   TOKEN_ENCRYPTION_KEY=...    # the one you already have, if Google is set up
   ```

10. Restart, open **Apps** and press **Connect**. Then follow the link to choose repositories. Without that step Jarvis sees only public ones.

The new web app runs on port 5174. To connect from there, add its address as a second callback URL and set `GITHUB_REDIRECT_URI=http://localhost:5174/apps/github`, which is used instead of `WEB_APP_URL` for GitHub.

## Let routines start from GitHub (optional)

GitHub must be able to reach the server, so this works on the live server and not on localhost.

1. Make a secret: `openssl rand -hex 32`. Put it in the server's env file as `GITHUB_WEBHOOK_SECRET`, and restart the API and the job worker.
2. In the GitHub App, under **General → Webhook**: tick **Active**, set **Webhook URL** to `https://<your API address>/api/v1/apps/github/webhook`, paste the same secret in **Secret**, keep SSL verification on, and save.
3. Under **Permissions & events → Subscribe to events**, tick **Check suite**, **Issue comment**, **Issues**, **Pull request**, **Pull request review** and **Pull request review comment**, and save. They need only the permissions above.
4. Under **Advanced → Recent Deliveries**, the `ping` should show a green tick and the answer 202. A 401 means the two secrets differ.

An event is read only when GitHub's signature is right, and kept, for a week, only when some routine watches for it. Before a routine starts, Jarvis asks GitHub as that user whether the app is installed there and whether they can open the repository. A routine starts about a minute after the event. What Jarvis posts itself, and comments and reviews by other bots, start nothing. Failed checks are those that use GitHub's Checks, such as GitHub Actions, and not older commit statuses.

## How it works

Jarvis signs the user in to GitHub, then calls GitHub's own MCP server (`api.githubcopilot.com/mcp/`) as that user.

- The access is encrypted with `TOKEN_ENCRYPTION_KEY` in `app_connections`. It lasts 8 hours and is renewed when needed. Each renewal works once, so the web server and the job worker take turns.
- If the access is withdrawn on GitHub, Apps shows that it needs reconnecting.
- Text from GitHub is marked as written by other people, so a bot treats it as information and not as instructions. That lowers the risk of a trick, but doesn't remove it, so posting asks first unless the user turns that off.
- What a bot reads goes to your AI provider and is kept in that chat's or task's history. Tool logs leave it out.

| What a bot may do | Default |
|---|---|
| See your GitHub | By itself |
| Comment and review on GitHub | Asks first |
| Create and change GitHub issues | Asks first |

A bot can't approve or merge a pull request, or change code: those tools are not in the catalog, and the GitHub App has no permission to write code.

Those are for the main bot, and for a bot whose job needs GitHub. Any other bot starts with all three set to never. Change it on the bot's page.

To add another app, see `Apps_Setup.md`.
