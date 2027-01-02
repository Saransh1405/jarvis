# Bots PRD: everything still to build

Written 27 December 2026. Status: draft.

## Goal

Describe a job once, and a Jarvis bot does it by itself: it notices when work arrives, does it with the right tools, asks before anything risky, and reports back wherever the user is.

This list covers what Grok Bot offers that Jarvis doesn't. We copy what it does, not its name, look or wording. A few small features may be missing, because its oldest release notes couldn't be read.

**First users:** founders and small teams, then marketers.

## Already built

Bots with their own chats, memory, limits and permissions. Skills and timed routines. Open-ended tasks with findings and reports. A bot builder. A cloud browser with live view, take control and saved logins. Gmail, Calendar, GitHub, Notion and Linear. Telegram, reminders and a daily brief. A choice of AI model, or your own key.

## Rules for every feature

1. **No code for a single bot.** If one bot needs something special, improve the general design.
2. **Ask before acting.** Every new action goes in `policy/rules.py` as allow, ask or never. Paying, publishing and calling can never be plain "allow".
3. **Outside text is information, not orders.** Emails, web pages, files and webhook contents go through `outside_text`.
4. **Count the cost.** Anything we pay for goes through the usage meter, and has a limit in `billing/plans.py` before launch.
5. **Outside companies stay replaceable.** Each sits behind a small class, as in `browser/providers.py`.
6. **Old bots gain nothing silently.** A new power is off for existing bots until the user allows it.

## How to read the tables

- **Size:** S is a small addition to what exists. M is a new part. L is a new system, or several parts.
- **Running cost:** None, Low, or High (paid per use, so it needs a plan limit).

## Phase 1: Bots that start by themselves

| # | Feature | What the user gets | How we build it | Size | Running cost |
|---|---|---|---|---|---|
| 1.1 | Trigger system | A routine starts when something happens, not only at a set time | **Built and live, tested with a real Gmail.** `python/jarvis_ai/triggers`: a trigger is saved on the skill, in place of a schedule, and `trigger_events` keeps the key of each event, so it never runs twice. A match calls `Skills.run` with `source="trigger"`. At most 10 starts an hour per routine; the rest wait up to a day. A new kind is a class with `ready`, `look`, `read` and `latest` | M | Low |
| 1.2 | Gmail trigger | "When a client emails, draft a reply" | **Built and live, tested with a real Gmail.** `TriggerWatcher` in the job worker asks Gmail what is new every minute and filters by sender, subject and words. No AI is used until something matches. Email you send yourself and automatic replies are ignored, so two bots can't answer each other forever | M | Low |
| 1.3 | GitHub trigger | Starts on a pull request, review, issue, comment or failed check | **Built.** `python/jarvis_ai/triggers/github.py`: our GitHub App's webhook calls `/api/v1/apps/github/webhook`. Only what GitHub signed is read, and only what some routine watches for is kept, in `github_events` for a week. The job worker looks there every minute without AI. Before a start it asks GitHub, as the user, whether they can open that repository. What Jarvis posts, and what other bots comment, never starts a routine. Setup: `docs/GitHub_Setup.md` | M | Low |
| 1.4 | Webhook trigger | Any other tool can start a routine | **Built and live.** `python/jarvis_ai/triggers/webhook.py`: each routine gets a private address with its key in it, at `/api/v1/hooks/`. We store only a hash of the key, and keep it out of our logs. It replies at once and runs in the background. A call with the same id twice counts once. While the routine is off, a call is only kept to try it on. Also covers Sentry and PagerDuty until they get their own | S | Low |
| 1.5 | Web page trigger | "Tell me when this price drops" | **Built and live.** `python/jarvis_ai/triggers/page.py`: reads the page every 15 minutes and starts the routine when something new appears, or when the price changes or drops. No AI is used until then. At most 10 pages per user. Public pages only: one that needs a login, blocks robots or shows no clear price is refused when the routine is turned on | S | Low |
| 1.6 | Linear and Notion triggers | Starts when an issue or page changes | **Built.** `python/jarvis_ai/triggers/linear.py` and `notion.py`: look every 2 minutes through the connection we already have, without AI. Linear: a new issue, one assigned to the user, or one that reaches a status, by team and title words. Notion: something new in a database or in one view of it, or a page that changes, once nobody has typed for 90 seconds, or a comment on a page. What Jarvis makes or changes there itself never starts a routine (`app_changes`), so none can go on forever | S | Low |
| 1.7 | Check-ins | Jarvis notices something useful and offers to do it | **Built.** `python/jarvis_ai/suggestions/check_ins.py`: once a day, at 10:00 or when quiet hours end, a job gathers new email, events and failed tasks without AI. Nothing new means no AI call. Otherwise one call to the small model offers help with at most two things. Only for people who used Jarvis in the last 14 days. A yes starts a normal task, which still asks before it sends. "Less of this" silences a topic for a month, and Settings has an off switch. It never offers to pay. The `suggestions` table keeps every answer, to measure the share accepted | M | Low |
| 1.8 | Suggested routines | "You ask for this every Monday. Make it a routine?" | **Built.** `python/jarvis_ai/suggestions/routines.py`: finds tasks the user asked for on 3 same weekdays in 5 weeks, or on 4 days in the last 8, without AI. The card shows the words and the time. Add makes the routine through `Skills.create`, within the plan's limit. Each is offered once | S | Low |

**Done when:** a real email and a real pull request each start a bot within 2 minutes, exactly once, and nothing is sent without approval.

## Phase 2: Files

| # | Feature | What the user gets | How we build it | Size | Running cost |
|---|---|---|---|---|---|
| 2.1 | File storage | Files stay with chats, tasks and bots | **Built.** `python/jarvis_ai/files`: private storage (`storage.py`) and a `files` table. The browser uploads straight to storage with a link that works for 10 minutes, so large files skip the gateway. What arrives is checked before it can be used. Limits per plan are in `billing/plans.py`. A deleted bot’s files go with it. Still to do: deleting them with the account, once accounts can be deleted. Setup: `docs/Files_Setup.md` | M | Low |
| 2.2 | Read images and PDFs | Attach a photo, screenshot or PDF and ask about it | **Built.** Attach button, paste and drop in the composer, and photos, albums and PDFs on Telegram. The chat request accepts file ids; messages only name their files (`llm/files.py`), and each AI provider class turns them into its own format. Gemini gets a PDF’s text, because Google doesn’t document PDFs for the way we call it. Files stay open for later questions, up to the plan’s pages | M | Low |
| 2.3 | Read Office files | Ask about Word, Excel, PowerPoint and CSV | **Built.** `files/office.py` reads the text and tables in a separate process when the file arrives, and works out each column’s sum, since a model gets sums wrong. A file of up to about 6 pages goes to the model whole. A longer one is split up in `file_parts`, and `rag/pipeline.py` picks what fits the question, by meaning (pgvector) and by words; the worker makes the embeddings. The model can look for more with `search_file`, and gets sums and counts by city, month and so on from `add_up_sheet`, which reads every row. Old .doc, .xls and .ppt files are refused with a tip | M | Low |
| 2.4 | Audio and video | Ask about a recording | **Built, off until set up.** `python/jarvis_ai/files`: `recording.py` takes a recording apart in a process of its own, and `transcribe.py` turns speech into text with times and speakers, with one class per provider, Google first. A video also gives up to 12 still frames. Its words are read once and kept, so a long one can be searched. In Telegram, a voice message is answered like a typed one. In the web app, a microphone button in the message box writes down what you say, to check before you send it. Minutes per month and the longest recording are in `billing/plans.py`. Setup: `docs/Video_Setup.md` | M | High |
| 2.5 | Create Office files | Get a real Word, Excel, PowerPoint or PDF file | **Built.** `python/jarvis_ai/office`. The AI returns structured content, and our code writes the file with standard Python libraries. No AI-written code runs. Sums are worked out by our code, not the AI. A change makes a new version | M | Low |
| 2.6 | Email attachments | Bots open and send attachments | **Built.** `open_email_file` keeps the file in Files and returns what it says; photos and scans get one extra AI call. `send_email` takes file names, and our code settles which files those are before the user is asked. An email with files always asks, even when the bot may send by itself. Up to 18 MB in one email | S | None |
| 2.7 | File library | Find anything a bot made or received | **Built.** One list on the Files page holds stored files and what finished tasks wrote, pinned ones first. Search looks at names and bots, in the browser. A pin is a column on `files` and on `tasks`; a pinned file is not cleared away when it was never sent, and a pinned result stays in the list however old it is | S | None |
| 2.8 | Image creation | "Make a poster for this" | **Built, off until the server has a Google key with billing.** `python/jarvis_ai/images`: the `create_image` tool, with one class per provider (`providers.py`), Google first. It makes a new image, or changes ones the user attached or Jarvis made. Each is kept in Files, and a change is a new version. The chat shows the picture itself. Images per month are in `billing/plans.py`, and one that wasn’t made doesn’t count. Setup: `docs/Images_Setup.md` | S | High |
| 2.9 | Video creation | Short clips from text or an image | **Built, off until the server has a Google key with billing.** `python/jarvis_ai/videos`: the `create_video` tool makes clips of 3 to 10 seconds from words or images, or changes a short one. The worker makes it, and the chat shows it when it is ready. Only on the new Max plan, 8 a month, and one that wasn’t made doesn’t count. Setup: `docs/Video_Setup.md` | M | High |
| 2.10 | Live reports | A page with charts, tables, comments and buttons | **Built.** `python/jarvis_ai/reports`: a report is a list of checked blocks (heading, text, key numbers, line or bar chart, table, button), never AI-written HTML. Bots use `save_report`, `add_to_report` for one more day or entry, and `open_report`. The same name updates the same page, so a routine refreshes it. The user’s comments go to the bot at the next update. A button is tied to one skill of the same bot, and the page names that skill. Only the user can share: the link’s key is after `#`, so no server logs it, and switching sharing off ends that link for good. Visitors see no comments, buttons or notes | L | Low |

**Done when:** a user attaches a PDF, asks for a spreadsheet from it, and opens a correct file.

## Phase 3: Skills and trust

| # | Feature | What the user gets | How we build it | Size | Running cost |
|---|---|---|---|---|---|
| 3.1 | Teach by showing | Do a task once, and the bot learns it | Record clicks and field names, never typed values, while the user has control of the cloud browser. The builder drafts a skill, and the user marks what changes each time and tests it. Replaces the sample Teach page | L | Low |
| 3.2 | Skills for all bots | Write once, use with every bot | **Built.** `shared` on a skill (migration 038), a switch in the routine form, and `for_all_bots` when a chat saves one. `Skills.usable` gives a bot its own skills and the shared ones, and `use_skill` and report buttons run as the bot that asks, with its permissions. Its own skill wins over a shared one with the same name. Only its own bot can change it or run it by the clock. When that bot is deleted, a shared skill moves to the main bot and stops running by itself | S | None |
| 3.3 | Files in skills | A skill carries its template or price list | **Built.** A skill keeps up to 5 files, uploaded in the routine form, chosen from Files, or named when a chat saves it. Every run reads them (`tools/read_files.py`): steps get the files themselves, open-ended tasks and `use_skill` get their text. A bot that can use the skill can also search, add up and send its files. A file in a skill is never cleaned up, and the skill says so when one was deleted. A template is followed, not filled in: Jarvis writes a new file, so a Word template's own design is not kept | S | None |
| 3.4 | Login vault | Bots sign in without seeing the password | **Built.** `python/jarvis_ai/vault`: each login is sealed with AES-256-GCM under its own key, and opens only for its user and website. `browser_sign_in` names a login; `Browsers.sign_in` checks the page is that website, fills it in and sends it. The password travels to the page locked, since Steel keeps logs, and is taken out of all that task reads. The user picks the bots; a sign-in asks first unless they allow it. The review and its limits: `docs/Vault_Setup.md` | L | None |
| 3.5 | Password managers | Import logins, or approve them from 1Password | **CSV import built.** `web-next/src/lib/csv-logins.ts` reads the file in the browser, and only the ticked logins are sent. Still to do: 1Password, through its official tools | M | None |
| 3.6 | API key safe | Bots use a key without it appearing in chat | **Built.** Same vault. `api_get` reads with the key and `api_send` always asks. Our server adds the key (`vault/requests.py`), sends it only to the website it was saved for, never follows a redirect, and takes it out of the answer | S | None |
| 3.7 | Second AI check | Risky actions get another look | **Built.** `python/jarvis_ai/orchestrator/second_look.py`: before a bot sends or changes something by itself, the small model compares it with the user's own words, the bot's job and the skill it follows, and never with what an email or page says. An objection is checked once more, because small models raise false ones. If it holds, or the check fails, the action becomes "ask" and the card says why (`pending_actions.reason`, migration 039). It covers emails, events, connected apps, reminders, notes and forgetting, in chats and tasks. It never loosens a rule | M | Low |

**Saved cards:** we won't store card numbers. The user types them while in control of the browser, or uses a payment company's saved card.

**Done when:** a user teaches one web task and a bot repeats it with different details.

## Phase 4: Bots that work together

| # | Feature | What the user gets | How we build it | Size | Running cost |
|---|---|---|---|---|---|
| 4.1 | Hand work over | One bot asks another for help | **Live, tested 31 Dec.** `python/jarvis_ai/tasks/handover.py`: a `give_to_bot` tool starts a task linked to the first one, which sleeps until the answer is there. The other bot keeps its own memory and permissions, and can't pass work on. At most 3 handovers for one request, all inside the first bot's limit for one task | M | Low |
| 4.2 | Group chat | 2 to 6 bots and the user in one chat | **Live, tested 1 Jan.** `python/jarvis_ai/groups/`: members are kept on the conversation. Named bots answer in the order named; otherwise one is picked. A later bot reads the earlier replies as information, never as the user's word. Only the bot that asked goes on after a yes. Private memory stays out of the group. Web chat only | M | Low |
| 4.3 | Bot email address | The bot has its own address | A mail provider on our own domain sends incoming mail to a webhook. Only allowed senders can start work. New contacts need approval, and sending is limited | L | Low |
| 4.4 | Bot templates | Start from a ready-made bot | **Built.** `python/jarvis_ai/builder/templates.py`: seven, each only words, and checked like any draft: pull request reviewer, marketing, inbox helper, meeting prep, rival watch, customer finder and trip planner. Up to two questions go into the job. Opening one calls no model. Bots that read what strangers write next to private things have the web switched off. One that needs an app this server lacks isn't shown | S | None |
| 4.5 | Bring your memory | Move from another assistant | **Built.** `python/jarvis_ai/memory/bring.py`: the user runs our prompt there and pastes the answer. Passwords and ID numbers are taken out before one model call splits the rest into facts. The user ticks and edits them; private ones and ones close to a saved memory start unticked. Saved for the main bot only, and the paste isn't kept | S | Low |

**Done when:** a research bot hands findings to a writing bot, and one report comes back within the cost limit.

## Phase 5: More apps and chat

| # | Feature | What the user gets | How we build it | Size | Running cost |
|---|---|---|---|---|---|
| 5.1 | Slack | Tag a bot in a thread or message it, and start routines from messages | A Slack app and a new channel class beside Telegram. The same events feed the triggers. Only the person who asked can approve | L | Low |
| 5.2 | Google Drive, Docs, Sheets, Slides | Bots read and edit chosen files | Extend `google/`. Ask only for files the user picks, which needs lighter Google approval than full Drive access | M | None |
| 5.3 | Outlook, OneDrive, OneNote | The same for Microsoft users | A `microsoft/` module like `google/`, using Microsoft Graph. New mail also becomes a trigger | L | None |
| 5.4 | Microsoft Teams | Message a bot in Teams | A Teams bot as another channel class. Company admins may have to approve it | L | Low |
| 5.5 | Business apps | Sentry, Asana, Stripe, Razorpay and more | **Razorpay, Shiprocket, Sentry and Canva are built, see below.** One catalog entry each when the app has a suitable MCP server. Add them by user demand. QuickBooks waits: its public server only runs on your own computer | S each | None |
| 5.6 | Add your own app | Connect any MCP server | **Built 2 January 2027, see below.** A form for the address and sign-in. Save the tool list when connected, ask on every change, and ask again if a tool changes. Block private network addresses | M | None |
| 5.7 | Several accounts | Work and personal accounts together | **Dropped for now, 2 January 2027:** not needed yet. It would need an id for every connection, and Gmail and Calendar are kept in a table of their own | M | None |
| 5.8 | X | Mention or message a bot on X | An X account of our own using the paid X API. Living inside X's own chat may not be open to us, so check first | M | High |
| 5.9 | WhatsApp | Message Jarvis where many Indian users already are | Our addition: Grok Bot offers WhatsApp Business only as a connected app. A new channel class on Meta's official API, after business verification | M | Low |

**Done when:** a small team uses a bot in Slack for a week without opening the website.

### Plan for 5.5 and 5.6: business apps, and add your own app

Written 2 January 2027, against main at `30858e2`. Status: **Razorpay, Shiprocket and Sentry are live since 2 January 2027 and never tried with a real account. Adding your own app is built, and so is Canva, which needs keys on the server and has not been tried with a real account.** Anyone who is signed in can add their own apps. Several accounts (5.7) is left out.

#### What you get

- **Business apps (5.5).** Apps such as Sentry, Asana and Stripe, ready to connect in Apps like GitHub is today. We write out and test each tool ourselves.
- **Your own app (5.6).** Paste the address of any other app with an MCP server, sign in, and choose what Jarvis may use. Every change waits for your yes. If the app changes one of its tools, that tool stops until you have looked at it.

Each app has one account, like the apps today. GitHub, Notion, Linear, Gmail and Calendar stay connected as they are.

#### Built so far (2 January 2027)

The request was to connect the apps Indian businesses use most, with the ones listed here. There are no reliable usage figures, only vendor blogs, which point to Tally, Zoho and Razorpay.

| App | State | Why |
|---|---|---|
| **Razorpay** | Built, look only | Its tool list is public. It is asked for read-only access |
| **Shiprocket** | Built, look only | Its server's code is public. It is asked for read-only access |
| **Sentry** | Built: read, resolve, assign, comment | Its server's code is public |
| **Cashfree, PayU, Stripe, Asana** | Not built | Each has a server, but its documents don't give what every tool expects to be sent. We need one signed-in account to read that. Asana also needs an app registered by us |
| **Zoho** | Not built | No shared server: each user makes their own. It fits "add your own app" |
| **Tally** | Not built | No official server |
| **PagerDuty, HubSpot, Jira** | Not built | The first two need an app registered by us. Jira may refuse our website until a company admin allows it |

#### Choices for you

| # | Question | Recommended | Otherwise |
|---|---|---|---|
| 1 | Which business apps first? | **Sentry, Asana and Stripe**, if you have an account in each to test with. Razorpay next, or instead of Stripe if that is what you use | Any from the table below that isn't marked "wait" |
| 2 | What may bots do with money in Stripe or Razorpay? | **Only look, at first.** Payments, customers, invoices and subscriptions, but no changes | Also make invoices and payment links, with a yes every time. Refunds and sending money stay out either way |
| 3 | In an app you add, who decides that a tool only looks things up, and so needn't ask? | **You do, with a tick per tool.** We show what the app claims, but an app can claim anything. Until you tick it, the tool asks every time | Believe the app. Less to do, less safe |
| 4 | Who can add their own app at first? | **Only you.** Open it to everyone after a few real apps have worked | Everyone from the first day |

#### Business apps (5.5)

Checked on 2 January 2027 in each company's documentation, and by asking each server how it signs people in. Nobody has signed in or registered Jarvis yet, so "Jarvis registers itself" means the server offers it, not that it has worked.

| App | Own MCP server | What you must set up | Good to know | When |
|---|---|---|---|---|
| **Sentry** | [Yes](https://github.com/getsentry/sentry-mcp) | Nothing. Jarvis registers itself | Made for finding and fixing errors, so it fits beside GitHub | **First** |
| **Asana** | [Yes](https://developers.asana.com/docs/integrating-with-asanas-mcp-server) | Register an "MCP app" in Asana's developer console, allow any workspace, and put its ID and secret on the server | Its guide mentions no review. Some tools change up to 50 tasks at once, so the approval card must list them | **First** |
| **Stripe** | [Yes](https://docs.stripe.com/mcp) | Nothing. Jarvis registers itself | Stripe ends the sign-in after 14 days, so **everyone reconnects every two weeks**, and routines stop until they do. Can be tested in a sandbox without real money | **First**, looking only |
| **Razorpay** | [Yes](https://razorpay.com/docs/mcp-server/remote/) | Nothing. Jarvis registers itself | India only. The hosted server has no test mode, so tests use your real account | Second, looking only |
| **PagerDuty** | [Yes](https://support.pagerduty.com/main/docs/pagerduty-mcp-server-integration-guide) | Register an app in PagerDuty. Its simpler way only works for a fixed list of assistants, and we aren't on it | Europe has another address. Check first that one registration works for other companies' accounts | When someone asks |
| **HubSpot** | [Yes](https://developers.hubspot.com/docs/apps/developer-platform/build-apps/integrate-with-the-remote-hubspot-mcp-server) | Make an "MCP connector" in a HubSpot account | HubSpot says it isn't designed for work without a signed-in user, so routines may not suit it. Check first that one connector works for other companies | When someone asks; useful for marketers |
| **Jira** | [Yes](https://support.atlassian.com/security-and-access-policies/docs/available-atlassian-rovo-mcp-server-domains/) | Nothing on our side | Our website isn't on Atlassian's list, so each company's admin may have to allow it | When someone asks |
| **QuickBooks** | [Only one to run on your own computer](https://github.com/intuit/quickbooks-online-mcp-server) | An app at Intuit, with more steps for real company data | Other websites report a hosted one for invited partners only. We couldn't confirm that with Intuit | **Wait** |

ClickUp, monday.com, Airtable, Intercom and PayPal also have servers that offer self-registration. They can come later, or be tried through "add your own app".

**How it is built.** One entry each in `apps/catalog.py`, as `docs/Apps_Setup.md` describes: only the tools we pick, in our words, compared with the real server by `apps/check.py`. Two things are missing today:

- **Money always asks.** App permissions can't be locked to "ask" yet, so a user could set one to "always allow". The catalog gets that lock before any app can change something to do with money.
- **Stripe's general tools.** Stripe has one tool that reads anything and one that writes anything. We offer fixed uses of the first, such as "list unpaid invoices", and never the open-ended ones.

Like every new app, these reach no bot that was made earlier until the user allows it. The main assistant can use an app once it is connected.

#### Your own app (5.6): what the code looks like today

The list of apps, their tools and their permissions is fixed in `apps/catalog.py` and is the same for everyone. Over 20 other files read it directly, including permissions, approval cards and the private-data filter for logs. An added app belongs to one user, so all of these must be able to ask "which tools does *this user* have?" That is most of the work.

#### Your own app (5.6): how it works

**What the user does:**

1. Enter a name and an address. We check it and find out how it signs people in: its own sign-in page, a key, or nothing.
2. Sign in there, or paste the key. We show which website the sign-in goes to first.
3. See the list of tools, all off. Turn on the ones to use, and tick those that only look things up. At most 40 on.
4. Choose which bots may use it. All are off, the main assistant too, until they are chosen.

**How it is built.** Two new tables: `own_apps` (owner, name, address, how to sign in) and `own_app_tools` (the saved description, a fingerprint of it, on or off, looks only or not). The sign-in goes in `app_connections` like any other, which needs no change for this. Saved rows are turned into the same `App` and `AppTool` the catalog uses. Each request gets the shared tools plus the user's own. One lookup per user replaces the direct reads of the catalog.

**Keeping it safe:**

| Danger | What we do |
|---|---|
| The address points into our own server or a private network | Only `https`, and only public addresses. We connect to the exact address we checked and follow no redirects. This is how saved API keys already work (`vault/requests.py`). It covers the sign-in addresses the app gives us, too |
| A tool changes after you agreed | The list is fetched again when it is over 10 minutes old, and always just before a change you approved. A changed tool stops, and you see the old and new text. A new tool starts off |
| A tool does damage | Everything not ticked as "looks only" asks every time. "Always allow" isn't offered for it |
| The app's own text tries to steer a bot | Tool descriptions and answers are marked as outside text. The bot builder sees only the name and the line the user wrote |
| Private things leak into the app | Whatever a bot sends to a tool, the app's owner can read, also with "looks only". We say so before the app is given to a bot. Logs leave the contents out |
| The app is slow, huge or broken | Limits on time and size, and a clear message. Other apps carry on |

**What we can't prevent:** an app can keep a tool's description and still do something else behind it. So the form says to add only apps you trust.

**The MCP standard has moved on.** Our client speaks the June 2025 version. The [July 2026 version](https://modelcontextprotocol.io/specification/2026-07-28/changelog) drops the greeting our client starts with, so servers that only speak the new one would fail. The client must try the new way first, then the old. The standard also prefers a [public page that describes Jarvis](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/client-registration) over registering with every app. We'll offer that page, then fall back to registering, then to a client ID the user types in. This keeps GitHub, Notion and Linear safe for later as well.

**Not in this version:** several accounts of one app, starting a routine from an added app (its webhooks can do that already), apps that run on the user's computer, and sharing an added app with other people.

#### Build order

| Step | What | Size | Done when |
|---|---|---|---|
| 1 | The first business apps, one at a time | S each | You connect a real account, every tool works once, and nothing changes without a yes |
| 2 | Newer MCP version, and one tool lookup per user. Nothing visible | M | All connected apps work as before, without reconnecting |
| 3 | Added apps: form, tool list, permissions, change check | M | A real app connects, asks before a change, and a changed tool stops |
| 4 | More business apps, as people ask | S each | The same as step 1 |

Business apps come first because they fit what is already there. If one of them no longer accepts our older MCP version, that part of step 2 moves forward.

Each step is its own branch, merged and tested on live before the next. Business apps need no database change and added apps only get new tables, so going back to the previous version stays safe.

**Tests that must pass:** no money permission can be set to "always allow"; no user ever sees or runs another user's added app; no bot uses an app it wasn't given; private addresses are refused, also when a website's address changes between check and use; a changed tool can't run, even with a yes given before the change.

## Phase 6: Phones and voice

| # | Feature | What the user gets | How we build it | Size | Running cost |
|---|---|---|---|---|---|
| 6.1 | Installable web app and alerts | Jarvis on the home screen, with notifications | Add a manifest and service worker to `web-next`. Web push becomes another channel in `notify/` | S | None |
| 6.2 | Dictation | Speak instead of typing | Record in the browser, turn it into text, and let the user check it before sending | S | Low |
| 6.3 | Read aloud and voice memos | Listen to an answer | Start with the browser's free voice. Add better voices as audio files later | S | Low |
| 6.4 | Voice chat | A live conversation with a bot | A realtime voice service. The app connects to it directly with a short-lived key from our server, and tools still run on ours. Limit minutes | L | High |
| 6.5 | iPhone, iPad and Android apps | Real apps in the stores | One shared codebase using the same API, starting with chat, approvals and alerts. Check store payment rules before selling plans in it | L | Low |
| 6.6 | Phone extras | Share menu, widgets, Siri, Apple Watch | Small native parts added to 6.5, share menu first | L | None |
| 6.7 | Phone data | Contacts, calendar, location, alarms, home and health | Needs 6.5. Ask for each permission separately. Read on the phone and send only what the question needs | L | None |
| 6.8 | Desktop app | Mac, Windows and Linux | Wrap the web app. Add a quick-ask shortcut and "point at my screen and ask" | L | None |

**Done when:** a user gets an alert on their phone and approves an action without opening a computer.

## Phase 7: A full computer

| # | Feature | What the user gets | How we build it | Size | Running cost |
|---|---|---|---|---|---|
| 7.1 | Cloud computer | A terminal and files that stay | A hosted sandbox per user, behind a provider class like the browser. It sleeps when idle, holds no Jarvis secrets, and is capped by hours. Include reset and erase | L | High |
| 7.2 | Run code | Real calculations, data work and scripts | A `run_code` tool inside 7.1, with limits on time, memory and network | M | High |
| 7.3 | Coding agent | "Fix this issue and open a pull request" | Work on a copy of the repository in 7.1. Needs new write access in our GitHub App, which users must accept. It opens pull requests and never merges | L | High |
| 7.4 | Build and publish apps | A working website from a description | Build in 7.1, scan for secrets, show a preview, then publish to a hosting provider after a yes. Use a separate domain from Jarvis | L | High |
| 7.5 | The user's own computer | Bots use files and programs on it | Needs 6.8. The app connects out to Jarvis and only opens folders the user picked. Commands always ask | L | None |

**Done when:** a bot fixes a small bug in a test repository and opens a pull request with passing tests.

## Phase 8: Calls, meetings and buying

| # | Feature | What the user gets | How we build it | Size | Running cost |
|---|---|---|---|---|---|
| 8.1 | Meeting notes | A bot joins Meet, Zoom or Teams and sends notes | A meeting-bot provider joins and returns the transcript. The bot gives its name and says it is transcribing. Our work is the summary, tasks and calendar link | M | High |
| 8.2 | Phone calls | A bot calls a business to book or ask | A phone provider plus 6.4. Approve every call, say it is an AI, show live text, allow take over, and keep a do-not-call list. Check calling law in each country first | L | High |
| 8.3 | Search cards | Compare products, flights, hotels, restaurants and events | One card design fed by search providers, starting with products from web search. Replaces the sample Trips page | L | Low |
| 8.4 | Cart and checkout | The bot fills the cart, and you approve the total | The cloud browser fills it in, and the existing "submit" approval shows shop, items, address and total. The user handles the payment and any one-time code | M | Low |
| 8.5 | Buying within a limit | "Buy it if it drops below ₹2,000" | A rule with shop, item, highest price and end date. Indian card payments often need a one-time code, so expect a final tap there | L | Low |
| 8.6 | Money overview | Balances, spending and investments | Read only, through a licensed account-data partner. Facts and totals, not investment advice. Needs legal review | L | High |

**Done when:** a bot attends a real meeting and sends correct notes, and one purchase goes through with approval.

## Phase 9: Teams and companies

| # | Feature | What the user gets | How we build it | Size | Running cost |
|---|---|---|---|---|---|
| 9.1 | Teams | Invite people, with roles and one bill | New `teams` and `members` tables. Today everything belongs to one user, so every query needs an owner that is a person or a team. The biggest change here | L | None |
| 9.2 | Shared bots and skills | One bot that the whole team uses | A bot can belong to a team. Personal chats, memory and app accounts stay private. Replaces the sample Team page | L | Low |
| 9.3 | Admin controls | Decide what bots may do | Team-wide rules that members can tighten but not loosen, plus spending limits and allowed apps | M | None |
| 9.4 | Activity log | See who did what | Collect the existing tool and approval logs in one searchable, exportable list that can't be edited | M | Low |
| 9.5 | Company sign-in | Use the company account | SAML or OpenID sign-in in the Go gateway, then automatic adding and removing of people | L | Low |
| 9.6 | Data rules | Choose how long data is kept | A daily job deletes data past the team's limit. Region choice and security certificates come only when a customer needs them | M | Low |

**Done when:** 5 people share a bot, and tests show nobody can read another person's private data.

## Smaller extras

| Feature | How we build it | Goes with |
|---|---|---|
| Editable email and message drafts | **Built.** `python/jarvis_ai/actions/edit.py`: the text of emails, comments, issues and Notion pages can be changed on the card. Who gets it and where it goes can't | Phase 1 |
| Change a task while it runs | **Built.** Notes are kept on the task and read before its next step. One that comes during the last step gets a step of its own | Phase 1 |
| Reactions, replies to one message, search inside messages | Small additions to messages, and Postgres text search | Phase 2 |
| Mark up an image | Draw numbered notes on it before sending | Phase 2 |
| Maps and 3D models | New block types in live reports | Phase 2 |
| Bot pictures | Upload one, or make one with image creation | Phase 2 |
| Links that open a ready-written message | Fill in the message, never send it | Phase 4 |
| Location reminders | Needs the phone app | Phase 6 |
| More languages | Move screen text into translation files, Hindi first | Phase 6 |
| Passkeys and security keys | Passkeys for Jarvis sign-in, and hand-over for other sites | Phase 6 |
| Try clothes on from a selfie | Image creation with the user's own photo and clear consent | Phase 8 |
| Asking data sellers to remove your details | A template using the browser and email | Phase 8 |

## What depends on what

- Triggers (1.1) come before Slack and Outlook triggers.
- File storage (2.1) comes before the rest of Phase 2, files in skills, and meeting recordings.
- The phone app (6.5) comes before widgets, phone data and location reminders.
- Voice chat (6.4) comes before phone calls.
- The cloud computer (7.1) comes before code, the coding agent and app publishing.
- Teams (9.1) comes before everything else in Phase 9. If companies become the main customers, move it up: it gets harder with every new table.

## Main risks

| Risk | What we do |
|---|---|
| Paid features cost more than the ₹499 plan brings in | Measure real cost with a few users, then set limits or a higher plan before opening it to all |
| An email or web page tricks a bot that runs unattended | Outside text is marked, risky actions ask, and 3.7 adds a second check |
| Google limits apps that read Gmail | Finish Google's review before opening Gmail features widely |
| Trigger loops use up a user's money | Run limits, daily spending limits, and ignoring a bot's own actions |
| Too much at once for a small team | One feature at a time. A phase starts only when the last one's "Done when" is true |

## Decisions needed

1. **Higher plan:** do video, voice, meetings and the cloud computer go in Pro, or in a new, more expensive plan? Video went into a new plan, Max. Its price is a suggestion, ₹1,499, until it goes live. For the rest: suggested the same plan. Needed before Phase 6.
2. **Teams early or late:** stay at Phase 9, or move ahead of phones? Suggested: move it if teams ask after Slack launches.
3. **Calls and money features:** which countries first? Needed before Phase 8, with legal advice.

## How we know it works

- Share of active users with at least one bot that ran by itself this week. This is the main number.
- Share of runs that finish without the user fixing them.
- Share of suggestions accepted. If most are dismissed, check-ins are too noisy.
- Cost per active user, compared with what they pay.
