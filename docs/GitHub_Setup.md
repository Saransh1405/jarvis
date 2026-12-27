# GitHub

Bots can read repositories, issues and pull requests, and post reviews, comments and issues after the user says yes.

## Set it up (once per server)

1. On GitHub, open **Settings → Developer settings → GitHub Apps → New GitHub App**.
2. Give it a name and your web address. The name becomes the end of its address, `github.com/apps/<slug>`.
3. **Callback URL**, exactly: `http://localhost:5173/apps/github`. On the live server, use your own address with `/apps/github`.
4. Keep **Expire user authorization tokens** on. Leave **Request user authorization (OAuth) during installation** off: sign-in must start in Jarvis.
5. Under **Webhook**, untick **Active**.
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
   GITHUB_REDIRECT_URI=http://localhost:5173/apps/github
   GITHUB_APP_SLUG=...         # from github.com/apps/<slug>
   TOKEN_ENCRYPTION_KEY=...    # the one you already have, if Google is set up
   ```

10. Restart, open **Apps** and press **Connect**. Then follow the link to choose repositories. Without that step Jarvis sees only public ones.

The new web app runs on port 5174. To connect from there, add its address as a second callback URL and use it in `GITHUB_REDIRECT_URI`.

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

Bots made before GitHub was added start with all three set to never. Change it on the bot's page.

## Add another app

Describe it in `python/jarvis_ai/apps/catalog.py`: its MCP server, sign-in addresses, actions and tools. Then add:

- `<id>_client_id`, `<id>_client_secret` and `<id>_redirect_uri` in `config/settings.py`
- its actions to the sample rules in both web apps, its approval words in `lib/api.ts`, and its card text
- a line like the one in `025_apps.sql`, so bots that exist already don't get it

It must have an MCP server that accepts a user's OAuth access as a bearer token.
