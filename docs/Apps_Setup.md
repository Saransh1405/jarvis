# Add an app

An app is one description in `python/jarvis_ai/apps/catalog.py`. The tools, permissions, bot builder, approval questions and Apps page in both web apps all come from it.

It needs an MCP server (Streamable HTTP) that accepts a user's OAuth access as a bearer token.

## Steps

1. Look up how it signs people in: `https://<its MCP host>/.well-known/oauth-authorization-server`.
2. Copy `GITHUB` in the catalog and change it:
   - **Tools**: write out only the ones bots should have. Nothing else can be called. Anything that changes something needs `reads=False`, `done` and `ask`.
   - **Ids**: if the app names things by id, set `about` on the tool so the user sees the name when they are asked. With `real_id`, people can use a short key such as ENG-12 and the id is looked up. Set `key` to report that short name when a change is done.
   - **Actions**: what the user allows, asks for or forbids. The first one must be seeing things. Reading is `allow` by default and changing is `ask`.
   - **For people**: `about`, `can`, `wont`, `lose`. **For the bot builder**: `cannot`, `mentioned`, and `can` on each action.
3. Set up sign-in, one of two ways:
   - **It has a `registration_endpoint`**: put that in `register_url`. Jarvis registers itself the first time someone presses Connect, so there are no keys to get.
   - **It doesn't**: register Jarvis on its website with the callback `<WEB_APP_URL>/apps/<id>`, then set `<ID>_CLIENT_ID` and `<ID>_CLIENT_SECRET` in `.env`.
4. If it was listed in `_UNCONNECTED` or in the prompt in `builder/draft.py`, take it out there.
5. Optional: give it an icon in `web-next/src/components/app/connect.tsx`. Without one it gets a plug.
6. Check that `site` is how its links really start: the docs may be out of date.
7. Run the tests, then connect a real account and compare the description with the real server:

   ```
   cd python && python -m jarvis_ai.apps.check <id>
   ```

   Then try every tool once. The check sees names, not whether the values make sense.

An app that registers itself shows up for everyone as soon as it is in the catalog, if `TOKEN_ENCRYPTION_KEY` is set.

## Who can use it

The main bot can use any connected app. A bot the user made can't, unless its job needs the app or the user allows it on the bot's page. So a new app never reaches bots that were made before it.

## How the main chat uses apps

The main chat can reach every connected app, so it doesn't send all their tools with each message. The model sees one line per app, from `about`, and calls `open_app` to get its tools. An app opens by itself when the user's message matches `mentioned` or has a link to it, and it stays open for the user's next few messages. Bots the user made have only the apps picked for them, and those are always open.

## Canva

Canva doesn't let Jarvis register itself, so the keys come from Canva once:

1. Open https://www.canva.com/developers/apps, create an app and choose **Outside Canva**.
2. Turn on **Canva MCP**, copy the client ID and generate a secret.
3. Add the redirect URL `<WEB_APP_URL>/apps/canva`.
4. Set `CANVA_CLIENT_ID` and `CANVA_CLIENT_SECRET` in `.env` and restart.

Canva reviews an app before people other than its developer can connect it. The tools and their arguments were written from Canva's docs and have not been run against a real account: after connecting, run `python -m jarvis_ai.apps.check canva` and try each one.

## Apps users add themselves

Under **Apps → Your own apps**, anyone can add an MCP server by its https address, with its own sign-in page, a key or token, or neither. It needs `TOKEN_ENCRYPTION_KEY` and `WEB_APP_URL`. The code is in `apps/own.py`.

- Only public addresses are reached, and redirects are not followed.
- Every tool starts off and no bot may use the app until the user chooses.
- Only tools the user marks as only looking run by themselves. Every other call waits for a yes, and "always allow" is not offered.
- A tool whose name, description or arguments change stops until the user has looked at it.
- An app that won't register Jarvis needs a client ID from its developer settings, with the return address `<WEB_APP_URL>/apps/own`.
- Not supported yet: routines that start from these apps, and servers that only speak the protocol's 2026-07-28 version.
