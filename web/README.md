# Jarvis web app

The Unfold design, built in Vite + React + TypeScript. It talks only to the Go gateway (`/api/v1/*`), which Vite proxies in dev.

```bash
cd web
npm install
npm run dev        # http://localhost:5173, proxies /api to the gateway (GATEWAY_PORT, default 8080)
npm run build      # type-checks, then builds to web/dist
```

Settings come from the repo-root `.env` (`envDir` is the repo root):

| Variable | Default | What it does |
|---|---|---|
| `GATEWAY_PORT` / `VITE_GATEWAY_URL` | `8080` | Where `/api` is proxied in dev |
| `VITE_SHOW_HARDCODED_UI` | `false` | `true` runs every screen on the sample data in `src/lib/hardcoded.ts`, already signed in, with no API calls. `false` uses the backend |
| `VITE_PORT` | `5173` | Dev server port |
| `VITE_USD_INR` | `88` | Rupees per dollar for cost display (costs are stored in USD) |

## Screens and the endpoints they use

| Screen | Route | Endpoints |
|---|---|---|
| Landing | `/` | none |
| Sign in / Create account | `/signin` | `POST /auth/signup`, `POST /auth/login` |
| Now | `/now` | `GET /reminders`, `GET /tasks?status=waiting`, `GET /usage`, `GET /conversations`, `GET /me/settings`, `GET /channels/telegram` |
| Chat | `/chat`, `/chat/:id` | `POST /chat/stream` (SSE), `GET /conversations`, `GET /conversations/:id/messages`, `POST /actions/:id/approve`, `POST /actions/:id/reject` |
| Usage | `/usage` | `GET /usage?days=&tz=` |
| New bot | `/bots/new` | `POST /bots/draft` proposes a setup from a description and saves nothing; `POST /bots/build` creates the checked one with its routines switched off |
| Bots | `/bots` | `GET /bots`, `PATCH/DELETE /bots/:id`, `GET /tasks`. Chat, Tasks and Memory take `?bot=<id>` and send it on as `bot_id`; without it they show the main bot |
| Bot | `/bots/:id` | Its routines: `POST /skills/:id/run` tries one, `POST /skills/:id/improve` turns feedback into new instructions and saves nothing, `PATCH /skills/:id` saves them or turns it on. Bots are also made and changed in a chat: its card is a normal approval, and `POST /actions/:id/approve` answers with the `bot_id` to open |
| Skills and routines | `/skills` | `GET/POST /skills`, `PATCH/DELETE /skills/:id`, `POST /skills/:id/run`, `GET /bots`. A routine is a skill with a schedule; the job worker starts it |
| Memory | `/memory` | `GET/PATCH/DELETE /memories`, `GET /memories/export` |
| Apps | `/apps` | `GET/DELETE /channels/telegram`, `POST /channels/telegram/link`, `GET/DELETE /connections/google`, `POST /connections/google/start` |
| Back from Google | `/apps/google` | `POST /connections/google/finish` |
| Apps such as GitHub | `/apps`, `/apps/:app` | `GET /connections/apps`, `POST /connections/apps/:id/start`, `POST /connections/apps/:id/finish`, `DELETE /connections/apps/:id` |
| Settings | `/settings` | `GET/PATCH /me/settings` (daily token budget is stored in `feature_flags.daily_token_budget`) |
| AI model | `/settings/models` | `GET /model-keys`, `POST /model-keys/models`, `POST /model-keys/active`, `PUT/DELETE /model-keys/:provider` |
| Plans | `/settings/plans` | `GET /billing`, `POST /billing/checkout`, `POST /billing/confirm`, `POST /billing/cancel` |
| Bell | header | `GET /notifications` |
| Tasks, Task detail | `/tasks`, `/tasks/:id` | `GET/POST /tasks`, `GET /tasks/:id`, `GET /tasks/:id/stream` (SSE), `POST /tasks/:id/cancel`, `POST /tasks/:id/retry`, approvals via `POST /actions/:id/approve` and `/reject` |

### Preview screens (UI ready, no backend yet)

These run on sample data from `src/lib/preview.tsx` and show a yellow **Preview** note. State lives in memory and resets on reload. To connect one, add its calls to `src/lib/api.ts`, swap the page from `usePreview()` to `useLoad(...)`, and remove its `PreviewNote`.

| Screen | Route | Phase in the full plan |
|---|---|---|
| Teach a task by recording it | `/skills/teach` | 1 |
| Files | `/files` | 0 |
| Now: "Needs you" and "I noticed" cards | `/now` | 1 |
| A bot's computer (browser, terminal, files, Take control, approval before paying) | `/bots/:id/computer` | 2 |
| Apps: Slack/Teams/calls, sites signed in to, MCP tool permissions | `/apps` | 2 / 3 |
| Team (channel feed, deadlines, team memory, people, audit log) | `/team` | 3 |
| Trips (flights, hotels, cart, cancel with refund) | `/trips` | 4 |

See `claude/JARVIS_Bot_Full_Product_Plan.md` in the project for the backend each one needs.

## Install on a phone

The app ships a web manifest, so it can be added to the home screen and opens full-screen like an app: on Android use Chrome's menu → *Install app*; on iPhone use Safari's Share → *Add to Home Screen*. This needs the site served over HTTPS (or `localhost`).

## Layout

```
src/
  lib/api.ts        every backend call
  lib/auth.tsx      token storage + sign-in state
  lib/hooks.ts      useLoad (signs out on 401), useToast
  lib/format.ts     ₹, dates, labels
  components/       Shell (header, nav, notifications), small UI pieces
  lib/preview.tsx   sample data + in-memory state for preview screens
  pages/            one file per screen
  styles.css        Unfold design tokens and components
```
