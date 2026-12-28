# Jarvis, new interface

A complete redesign of the Jarvis web app. It talks to the same gateway as the live app in `../web`, and this folder doesn't touch that one.

## Run it

```bash
npm install
npm run dev
```

Open http://localhost:5174 and sign in with your Jarvis account. It reads the `.env` in the project root:

| Setting | What it does |
| --- | --- |
| `VITE_GATEWAY_URL` | Where `npm run dev` sends `/api` calls. Without it, `localhost` on `GATEWAY_PORT`. **If this is your live server, the dev app works on real accounts.** |
| `VITE_SHOW_HARDCODED_UI=true` | Sample data instead of the gateway. Any email and made-up password signs you in, and the account menu can show how screens look when loading, empty or offline. |
| `VITE_USD_INR` | Rupees per dollar for showing costs. 88 if left out. |

A built app calls `/api` on its own address, so serve `dist` behind the same proxy as the live app, with unknown paths going to `index.html`.

Google sends people back to `GOOGLE_REDIRECT_URI`, which points at the live app's port 5173. To connect Google from here, set it to `http://localhost:5174/apps/google` (or this app's real address) and add that address in Google Cloud too.

GitHub works the same way with `GITHUB_REDIRECT_URI` and `/apps/github` (see `../docs/GitHub_Setup.md`). Apps that need no keys use `WEB_APP_URL`, so set that to `http://localhost:5174`.

## Where things are

| Folder | What it holds |
| --- | --- |
| `src/styles.css` | Every colour, radius and shadow, for light and dark |
| `src/components/ui` | shadcn/ui parts, tuned to those tokens |
| `src/components/app` | Jarvis parts: page frame, approval card, composer, table, forms |
| `src/pages` | One file per screen, loaded when opened |
| `src/data/store.ts` | Loads, refreshes and changes everything. Screens never call the gateway themselves |
| `src/lib/api.ts` | The gateway's calls. A near copy of `../web/src/lib/api.ts`, so change both together |
| `src/lib/hardcoded.ts` | The pretend gateway for sample data. An exact copy of the one in `../web` |

## Making a bot

`/bots/new` sends the description to `POST /bots/draft`, which answers with questions, a refusal or a setup, and saves nothing. The checked setup goes to `POST /bots/build`, which makes the bot, its rules and its routines together. Routines start off. Each one runs at a set time, when an email arrives, when a web page or its price changes, when something happens in Linear or Notion, when another app calls its private address (`routine-address.tsx`), or only when asked (`WhenFields` in `components/app/routine-form.tsx`).

On the bot's page, each routine can be tried, changed and turned on. Feedback goes to `POST /skills/:id/improve`, which answers with new instructions and saves nothing. A run of a routine that is off doesn't count as something the bot already told you.

## Rules of the design

- **Coral means Jarvis needs you.** The logo's dot, the count and approval cards use it. Never use it for decoration, charts or errors.
- In light mode, blue is for actions and links. In dark mode, main buttons are white on warm near-black, and blue is only for links and data. One main button per screen.
- One typeface, Hanken Grotesk. Sentence case everywhere.
- Deleting a routine or a memory waits a few seconds so Undo can stop it. Things that can't be undone ask first.
- In the signed-in app, motion only answers something the person did, or shows work in progress. It respects reduced motion.
- The landing page has more, built from `src/components/motion`. Its light shows whose turn it is: blue working, coral needs you, green done. The scroll story is pinned with GSAP, and is a normal page with reduced motion or on very short screens. Don't use that folder on sign-in or inside the app.
- Use `Page` for each screen. It handles the title, loading, errors and Try again.

## Not possible until the gateway can do it

These were in the first design and were taken out, because nothing on the server does them:

- Password reset, deleting an account, and resuming a cancelled plan
- Renaming or deleting a chat, deleting a task, marking a reminder done
- Editing an email before approving it, or undoing an approval. It's carried out straight away
- Suggestions on Home, and files stored on their own. Files shows what finished tasks wrote
- Weather in the morning brief

The email shown in the account menu is remembered on the device, because the server doesn't send it back.

## Credits

shadcn/ui, Tailwind CSS, Motion, GSAP, Lucide, TanStack Table, cmdk and Sonner. The shimmer on work in progress is from Magic UI. The composer's changing examples are inspired by Aceternity UI. taste-skill was used as design guidance and is not a dependency.
