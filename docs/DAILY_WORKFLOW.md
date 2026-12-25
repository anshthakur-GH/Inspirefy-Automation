# Daily workflow for Claude Code

Run from the project root with `.venv/Scripts/python.exe`. Stop at each **ASK**.

1. `-m inspirefy discover`. Show the top 5 (title, channel, views, length, licence, link). **ASK** which one to use.
2. `-m inspirefy fetch "<url>"`. Read all of `data/videos/<id>/prompt.txt`, follow it, and save the JSON answer to `data/videos/<id>/reply.json`. Rate honestly: a video with two good moments should give two clips.
3. `-m inspirefy pick <id>`. If clips were dropped, don't raise ratings to get them through; fix real mistakes only (length, over-long title).
4. `-m inspirefy render <id>`. Clips go to `clips_generated/<date>/not_published`, next to `original`. Extract a frame from each clip and check the hook, captions and framing.
5. Show the clips with title, speaker, length and score. **ASK** for approval. Delete rejected entries from `picks.json`.
6. `-m inspirefy upload <id>` (`--clips 1 3` for some) shows the times. After approval, add `--confirm`: YouTube gets all clips, first one now and the rest 2 hours apart; Instagram gets only the first.
7. The user posts the other clips on Instagram, using `instagram_captions.txt` in the `not_published` folder. `-m inspirefy tidy` then moves those to `published`.
   If asked to post all of them to Instagram, use `upload <id> --instagram-gap 15 --confirm` in the background; it keeps the PC awake.

Rules

- Original voice, no voiceover. `render` adds quiet music from `Viral audio`.
- Never name a speaker you aren't sure of, and never put words in quotes they didn't say.
- Never commit `.env`, `secrets/`, `clips_generated/` or `data/`.
- Never use another channel's login here.
