# Recordings and videos setup (Google Gemini)

Two parts, each with its own switch. Both stay off until set, and both need files first: `docs/Files_Setup.md`.

- **Recordings:** people attach audio and video, and ask about it. Works for MP3, M4A, WAV, OGG, FLAC, AAC, MP4, MOV and WebM. This also turns on the microphone button in the message box.
- **Videos:** Jarvis makes clips of 3 to 10 seconds from words or images, or changes a clip of up to 15 seconds.

## 1. Turn on billing at Google

1. In [Google AI Studio](https://aistudio.google.com/api-keys), find the project of the key you use, and set up billing for it.
2. Set a monthly spending limit there too, so a mistake can't become a large bill.

Making videos doesn't work at all without billing. Listening does, but Google may then use what people send to improve its products, so turn billing on before real people use it.

## 2. Create the Max plan at Razorpay

Making videos comes with a higher plan, **Max**, at ₹1,499 a month. Skip this step to turn on only recordings.

To change the price or limits first, edit `python/jarvis_ai/billing/plans.py`. Then, from the `python` folder, with the Razorpay keys in `.env`:

```bash
.venv/bin/python -m jarvis_ai.billing.setup max
```

It prints one line for the next step. Test and live plans are separate, so run it once with each pair of keys. Until the server has that line, the other plans keep working and Max isn't shown.

## 3. Tell the server

In `/opt/jarvis/.env`:

```
RECORDING_PROVIDER=gemini
VIDEO_PROVIDER=gemini
GEMINI_API_KEY=<the key from that project>
RAZORPAY_PLAN_MAX=<from step 2>
```

Then restart:

```bash
/opt/jarvis/repo/infra/production/deploy.sh restart
```

## 4. Check it

1. Attach a short voice recording and ask "What was said, and when?". The answer gives times.
2. Attach a short video and ask what it shows. The answer uses its sound and still pictures from it.
3. In the message box, tap the microphone, speak, and tap the tick. Your words appear in the box, to check before you send them.
4. In Telegram, send a voice message. Jarvis answers it like a typed one.
5. On the Max plan, write "Make a 5 second video of a kettle boiling on a stove". A box shows that it is being made, and the video takes its place in a few minutes. A notification says it is ready.
6. Write "Make it night time". That is version 2, and both are in **Files**, **Videos**.

To try Max without paying, use Razorpay's test mode on your own computer (`docs/Payments_Setup.md`), or set `PLAN_LIMITS_ENABLED=false` there. Each video still costs real money at Google.

If something is off, look in the logs for `recordings are off`, `videos are off`, `gemini could not listen` or `gemini videos answered`. The API listens to recordings, and the worker makes the videos asked for in chats.

The public page doesn't mention Max, recordings or videos yet. Add them in `web-next/src/data/constants.ts` once they are on.

## Limits

In `python/jarvis_ai/billing/plans.py`, for each calendar month:

| | Free | Own key | Pro | Max |
|---|---|---|---|---|
| Minutes of recordings | 10 | 60 | 120 | 600 |
| Longest recording | 10 min | 30 min | 60 min | 120 min |
| Videos | 0 | 0 | 0 | 8 |

- Speaking a message uses the same minutes, and one can be up to 3 minutes long.
- Minutes are rounded up, so a message of ten seconds uses one. A video without sound uses none. A recording that couldn't be heard doesn't count, and neither does a video that wasn't made.
- The size of a file is limited too, from 10 MB on Free to 200 MB on Max. Telegram allows 20 MB.
- These always use the server's key, so an Own key user whose key is off gets the Free numbers.

## Cost

Checked on 30 December 2026: [Google's prices](https://ai.google.dev/gemini-api/docs/pricing).

| | Model | Cost |
|---|---|---|
| Recordings | `gemini-transcribe-1` | about $0.0032 (₹0.30) a minute |
| Videos | `gemini-omni-1.2-flash` at 720p | about $0.07 (₹6) a second, so ₹62 for 10 seconds |

Someone on Max who uses up every video, recording and image costs about ₹840 of the ₹1,499, before chats and tasks.

`TRANSCRIBE_MODEL` and `VIDEO_MODEL` pick other models. Add their prices to `python/jarvis_ai/llm/pricing.py`, or their cost shows as unknown.

## What it can't do

- A computer writes down the words, so names and numbers may be wrong. Jarvis is told so.
- In recordings over 15 minutes, it doesn't say who is speaking.
- From a video it sees up to 12 still pictures, not the movement between them.
- Google refuses some videos, such as ones of recognizable people.

## Privacy

- Google gets the sound of a recording, and is asked not to store it. The chat's AI gets the words and the still pictures.
- Google has to store a made video for a moment so that it can be downloaded. Jarvis deletes it there right after.
- What is said into the message box is never stored, and neither is a voice message in Telegram. Other recordings are in **Files** until deleted.
- Google puts an invisible mark (SynthID) in every video, which says it was made by AI.
