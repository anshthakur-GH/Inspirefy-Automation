# Inspirefy Automation

Finds motivational videos on YouTube, clips the strongest 5-60 second moments, renders them as captioned vertical videos with the **original audio**, and posts them to the Inspirefy YouTube channel and Instagram account.

```
discover -> fetch -> pick -> render -> (you review) -> queue -> post
```

| Step | What it does |
|---|---|
| `discover` | Searches motivational topics and speakers, filters out music and off-topic videos, ranks the rest |
| `fetch` | Downloads the video and transcribes it with Whisper, with a time for every word |
| `pick` | Chooses the clips (see [How clips are chosen](#how-clips-are-chosen)) |
| `render` | 1080x1920, blurred background, yellow hook line, word-by-word captions, levelled volume |
| `queue` | Gives each clip one posting slot shared by both platforms |
| `post` | YouTube: uploads now, goes public at the slot. Instagram: publishes the next due clip |

## Setup (Windows)

Needs Python 3.12 and `ffmpeg` on PATH.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Optional GPU transcription (NVIDIA): `pip install nvidia-cublas-cu12 nvidia-cudnn-cu12`. Without it, the CPU is used.

### YouTube

1. In Google Cloud Console, enable **YouTube Data API v3** and create an OAuth client of type **Desktop app**. Save it as `secrets/client_secret.json`.
2. Run `python -m inspirefy login` and choose the **Inspirefy** channel.
3. Copy the channel ID it prints into `youtube.channel_id` in `config.json`.

While the Google app is in "Testing" status, the sign-in can expire after 7 days; run `login` again.

### Instagram

Uploading local files requires a **professional** Instagram account linked to a Facebook Page, and a Meta app using **Facebook Login for Business** (not "Instagram Login") with `instagram_basic`, `instagram_content_publish` and `pages_read_engagement`.

1. Create a file named `.env` in this folder:

   ```
   IG_USER_ID=<Instagram professional account ID>
   IG_ACCESS_TOKEN=<Facebook Page access token>
   ```
2. Set `instagram.username` in `config.json`.

### Check both

```
python -m inspirefy check
```

This posts nothing. Uploads are refused if the login belongs to a different channel or account than the one in `config.json`.

## Daily use

```
python -m inspirefy discover
python -m inspirefy fetch "https://www.youtube.com/watch?v=VIDEO_ID"
python -m inspirefy pick VIDEO_ID
python -m inspirefy render VIDEO_ID        # watch the clips before going on
python -m inspirefy queue VIDEO_ID
python -m inspirefy post youtube           # preview
python -m inspirefy post youtube --confirm
python -m inspirefy status
```

Videos are saved by the date they were downloaded:

```
clips_generated/
  2026-12-25/
    original/    the downloaded source videos
    clips/       the rendered clips
```

File names end with the YouTube video ID, so clips can be matched to their source. Transcripts and picks are kept in `work/VIDEO_ID/`. None of this is committed.

Working with Claude Code? Follow [docs/DAILY_WORKFLOW.md](docs/DAILY_WORKFLOW.md).

Instagram's API has no scheduling option, so `post instagram --confirm` publishes at most one due clip per run. To automate it, have Windows Task Scheduler run it every 30 minutes from this folder. The PC must be on at the time.

## How clips are chosen

The transcript is split into numbered sentences. The model answers with sentence numbers, so a clip cannot start or stop mid-sentence. It rates each moment from 0 to 10, and the code does the rest:

| Criterion | Weight | Minimum |
|---|---|---|
| Hook: would the first sentence stop a scroller? | 25% | 6 |
| Value: something to do, or a new way to see life | 20% | |
| Standalone: makes sense without the full video | 15% | 7 |
| Emotion: conviction, vulnerability, intensity | 15% | |
| Quotable: a line worth saving or sending | 15% | |
| Payoff: the last sentence lands | 10% | 6 |

Clips need 70/100 overall, last 5-60 seconds, cannot overlap, and at most two share a theme. Sponsor reads, sales pitches, intros and anything that distorts the speaker's meaning are excluded.

`LLM_PROVIDER` in `.env` selects who does the rating:

- `manual` (default): writes `work/<id>/prompt.txt`; Claude or you save the answer as `work/<id>/reply.json`, then run `pick` again. No API key.
- `gemini` (`GEMINI_API_KEY`, `pip install google-genai`) or `openai` (`OPENAI_API_KEY`, `pip install openai`): automatic.

## Settings

`config.json` holds search terms, clip limits, posting hours, tags, hashtags and footers. Default schedule: at least 4 hours apart, at most 3 a day, 8:00-23:00 New York time.

Optional `.env` values: `WHISPER_MODEL` (default `small`; use `medium` for Hindi or heavy accents), `WHISPER_DEVICE` (`auto`, `cpu`, `cuda`).

`discover` uses 20 of YouTube's 100 free searches per day. That limit is shared by everything using the same Google Cloud project.

## Rights

Most speeches, podcasts and their background music are copyrighted. Crediting the source does not grant permission, and either platform may mute, block or strike a clip. `discover --creative-commons` limits results to videos whose uploader allows reuse; otherwise, get permission where you can.

## Tests

```
python -m unittest discover -s tests
```

## Credits

Adapted from [AI-Youtube-Shorts-Generator](https://github.com/Anil-matcha/AI-Youtube-Shorts-Generator) (MIT; see `LICENSE`).
