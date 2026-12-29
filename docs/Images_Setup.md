# Images setup (Google Gemini)

Lets Jarvis and its bots make images, and change ones people attach or that it made. Images stay off until this is done.

Files must be on first, because images are kept there: `docs/Files_Setup.md`.

## 1. Turn on billing at Google

Google has no free tier for images. A key without billing gets the error `limit: 0 ... on Free Tier`.

1. In [Google AI Studio](https://aistudio.google.com/api-keys), find the project of the key you use, and set up billing for it.
2. Set a monthly spending limit there too, so a mistake can't become a large bill.

## 2. Tell the server

In `/opt/jarvis/.env`:

```
IMAGE_PROVIDER=gemini
GEMINI_API_KEY=<the key from that project>
```

This works whichever AI answers the chats. Then restart:

```bash
/opt/jarvis/repo/infra/production/deploy.sh restart
```

## 3. Check it

1. In a chat, write "Make a poster for a book fair on Sunday at 10 am". The poster shows under the answer in about half a minute.
2. Write "Make the background dark blue". The new one is version 2, and both are in **Files**, **Images**.

If Jarvis says images can't be made right now, look for `gemini images answered` in the API's log. If it doesn't offer to make images at all, look for `images are off`.

## Limits

`images` in `python/jarvis_ai/billing/plans.py`, for each calendar month:

| Free | Own key | Pro |
|---|---|---|
| 2 | 10 | 30 |

- A change counts as one image. One that wasn't made doesn't count.
- Images always use the server's key, so an Own key user whose key is off gets the Free number.
- Each also counts toward its bot's daily spending limit.

## Cost

About $0.034 (₹3) for each image with `gemini-nano-banana-3` at 1K, plus a little for the words and any images it starts from. Checked on 29 December 2026: [Google's prices](https://ai.google.dev/gemini-api/docs/pricing).

`IMAGE_MODEL` picks another Gemini image model. Add its price to `python/jarvis_ai/llm/pricing.py`, or its cost shows as unknown.

## Privacy

- Google gets the description and any image it starts from, and is asked not to store them (`store: false`).
- Google puts an invisible mark (SynthID) in every image, which says it was made by AI.
