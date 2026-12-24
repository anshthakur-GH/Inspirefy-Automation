# What changed from the GTA pipeline

| Area | Before | Inspirefy |
|---|---|---|
| Search | 10 fixed GTA 6 terms | 30 motivational topics and speakers, 10 a day in rotation |
| Freshness | Last 24-48 hours | Any age: good speeches don't expire |
| Ranking | Views per hour, engagement, breakout, recency | Reach 35%, engagement 30%, views vs. channel size 20%, views per day 15% |
| Filters | GTA title, 500k+ subscribers | Motivational topic, 50k+ views, 4-180 min; no music, sleep or affirmation videos |
| Clip choice | One overall virality score from the model | Six rated criteria; score, minimums and variety computed in code |
| Clip edges | Model-supplied timestamps | Whole sentences only |
| Length | 18-35 s | 5-60 s: quote, lesson or story |
| Audio | Original or replaced voiceover | Original only |
| Look | Blurred background, yellow hook, red word highlight | Same; also handles vertical sources |
| Posting | Two YouTube channels | One YouTube channel and Instagram Reels |
| Safety | Gap and daily cap | Same, plus an account check, a preview by default and no double posts after a crash |

Not carried over: MuAPI cloud mode, voiceover scripts, face-tracking crop, one-off batch scripts, dashboard and MongoDB, second-channel queue, old transcripts.

## Next

1. Connect both accounts and pass `check`.
2. Post one approved test clip to each platform.
3. Schedule the Instagram run.
4. After about 30 posts, compare retention by clip type and theme, and adjust the weights.
5. Add Instagram videos as sources. YouTube only for now.
