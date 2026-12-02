# English Shorts Python Project - Claude Handoff

## Purpose

This Windows-oriented Python project generates 9:16 short-form educational English videos. It produces four main content types through a shared rendering engine, plus themed Diwali variants and a multi-platform uploader:

- Multiple-choice quiz / grammar videos
- English word and Hindi meaning videos
- Idiom explanation videos
- Wrong-sentence versus corrected-sentence videos
- Diwali-themed quiz and wrong/correct greeting videos

The normal output format is 1080x1920 MP4 video using H.264/AAC when FFmpeg is available. Preview mode renders selected scenes as PNG images for quick visual checks.

## Most Important Entry Points

1. **Full project runner:** [run_all.py](/D:/english_shorts_python_starter/run_all.py)
   - Wrapper that delegates to `Scripts/run_all.py`.

2. **Content orchestration:** [Scripts/run_all.py](/D:/english_shorts_python_starter/Scripts/run_all.py)
   - Refreshes Google Sheets.
   - Runs one content type or every content type.
   - Supports preview mode, row limits, and custom output roots.

3. **Shared engine:** [Scripts/english_short_generator.py](/D:/english_shorts_python_starter/Scripts/english_short_generator.py)
   - Main shared implementation for configuration, styling, fonts, backgrounds, branding, audio, voice clips, sheet access, video encoding, and preview rendering.
   - Imported by the word, idiom, wrong/right, and Diwali generators.

4. **Global configuration:** [config.json](/D:/english_shorts_python_starter/config.json)
   - Source-of-truth settings for branding, styles, audio, Google Sheets, data fallbacks, and content-type-specific behavior.
   - `config (2).json` appears to be a duplicate/backup copy and is not the default passed by the scripts.

## Available Generators

| Script | Input format | Output folder | What it creates |
|---|---|---|---|
| [Scripts/english_short_generator.py](/D:/english_shorts_python_starter/Scripts/english_short_generator.py) | Quiz CSV / Google Sheet | `Output/Quiz` | Question with three choices, countdown, answer, explanation, CTA |
| [Scripts/word_short_generator.py](/D:/english_shorts_python_starter/Scripts/word_short_generator.py) | `word, meaning, meaning_hi, example, example_hi, pos` | `Output/WordMeaning` | Word, English/Hindi meaning, English/Hindi example |
| [Scripts/idiom_short_generator.py](/D:/english_shorts_python_starter/Scripts/idiom_short_generator.py) | `idiom, meaning, example, origin` | `Output/Idioms` | Idiom, meaning, example, origin/fun fact |
| [Scripts/Wrong_right_short_generator.py](/D:/english_shorts_python_starter/Scripts/Wrong_right_short_generator.py) | `wrong_sentence, correct_sentence, explanation, example` | `Output/WrongRight` | Wrong sentence, countdown, struck-through mistake, corrected sentence, why |
| [Scripts/interview_short_generator.py](/D:/english_shorts_python_starter/Scripts/interview_short_generator.py) | Interview CSV / Google Sheet | `Output/Interview` | Interview question, weak and strong answers, and why the strong answer works |
| [Scripts/paragraph_short_generator.py](/D:/english_shorts_python_starter/Scripts/paragraph_short_generator.py) | Paragraph CSV / Google Sheet | `Output/Paragraph` | Read-along paragraphs with karaoke-style word highlighting |
| [Scripts/hired_short_generator.py](/D:/english_shorts_python_starter/Scripts/hired_short_generator.py) | Hired CSV / Google Sheet | `Output/Hired` | Compare two interview answers, reveal the stronger candidate, and explain why |
| [Scripts/diwali/diwali_short_generator.py](/D:/english_shorts_python_starter/Scripts/diwali/diwali_short_generator.py) | Quiz-style CSV / sheet | `Output/Diwali` | Diwali-themed quiz with animated decorations and effects |
| [Scripts/diwali/diwali_greeting_generator.py](/D:/english_shorts_python_starter/Scripts/diwali/diwali_greeting_generator.py) | Wrong/right-style data | `Output/Diwali` | Diwali-themed wrong-to-correct greeting format |

## Shared Rendering and Media Pipeline

The code generally follows this flow:

1. Load `config.json` and deep-merge script-specific defaults.
2. Resolve data from:
   - `--input`, if supplied
   - a configured Google Sheet URL
   - a local CSV fallback
3. Validate required CSV columns and row values.
4. Select a visual style/theme in cycle or random mode.
5. Build static PIL/Pillow frames for question and answer scenes.
6. Animate text/cards/countdown/transitions and optionally place branding or decorations.
7. Build a NumPy audio timeline.
8. Mix optional voice clips, beeps/riser sounds, and background music.
9. Encode the timeline with FFmpeg, or fall back to OpenCV where the code allows.

Core technologies:

- Python 3.13 virtual environment: `.venv`
- Pillow/PIL for text and image composition
- NumPy for audio/frame timing and animations
- OpenCV package as an encoding/processing fallback
- FFmpeg for decoding voice/music and H.264 video encoding
- Standard `csv`, `urllib`, `argparse`, and `subprocess` modules

The project is currently developed on Windows. Project paths are resolved relative to the repository rather than relying on the shell's working directory.

## Data Sources

Google Sheets are configured in `config.json` and downloaded by [Scripts/sync_google_sheets.py](/D:/english_shorts_python_starter/Scripts/sync_google_sheets.py).

Current local data:

- [Input/Quiz/quiz_questions.csv](/D:/english_shorts_python_starter/Input/Quiz/quiz_questions.csv)
- [Input/WordMeaning/word_meaning.csv](/D:/english_shorts_python_starter/Input/WordMeaning/word_meaning.csv)
- [Input/Idioms/idioms.csv](/D:/english_shorts_python_starter/Input/Idioms/idioms.csv)
- [Input/WrongRight/wrong_right.csv](/D:/english_shorts_python_starter/Input/WrongRight/wrong_right.csv)
- [Input/Diwali/diwali_quiz.csv](/D:/english_shorts_python_starter/Input/Diwali/diwali_quiz.csv)

The sheet synchronization utility:

- Converts normal Google Sheets edit URLs to CSV export URLs.
- Replaces each configured local fallback CSV.
- Supports `quiz`, `word`, `idiom`, `diwali`, `wrongright`, `interview`, `paragraph`, `hired`, or `all`.
- `run_all.py all` skips Diwali sync and rendering; run `run_all.py diwali` to generate it separately.
- Uses public/viewer-accessible sheet URLs; private sheets require sharing or a different authenticated implementation.

## Configuration Areas

The main `config.json` sections are:

- `fonts_dir`: project font directory
- `branding`: logo, social follow block, opacity, size, and corner placement
- `background` and `background_presets`: shared quiz-style backgrounds
- `styles`: reusable visual styles for English content
- `style_mode`: `cycle` or `random`
- `audio`: volume, music folder, fades, ticking, risers, and transition settings
- `data_source`: quiz sheet URL and local fallback
- `english`: quiz colors and voice clips
- `word`: word sheet, fallback CSV, labels, timing, colors, and voice settings
- `idiom`: idiom sheet, labels, timing, and voice settings
- `diwali`: theme colors, decor, fireworks, diyas, string lights, music/sound toggles
- `wrongright`: sheet/fallback, labels, duration, colors, configurable voice gaps, and styles
- `interview`: sheet/fallback, labels, durations, voice clips, images, and styles
- `paragraph`: sheet/fallback, read-aloud timing, voice, images, and styles; supports `--tts`
- `hired`: sheet/fallback, candidate comparison, voice clips, and styles; `--tts` narrates the
  question, both answers, verdict reason, and optional weak point, with clips scheduled sequentially

Interview, Paragraph, and Hired generation support Edge TTS through `run_all.py --tts`; install it
with `python -m pip install edge-tts` if it is not already available. To randomly select one English
voice per video across TTS-enabled generators, set `tts.voice_en` in `config.json` to a list of Edge
TTS voice IDs, for example `["en-IN-NeerjaNeural", "en-US-AriaNeural", "en-GB-SoniaNeural"]`.
Fixed narration cues are synthesized from the same per-video voice selection, rather than reusing a
shared audio file from a previous run. Row-specific recordings supplied in the data remain in use.

Visual styles and themes may be overridden within a content-specific section, while the top-level style list is shared as a default.

## Brand and Asset Layout

- [branding/](/D:/english_shorts_python_starter/branding): logos and social graphics
- [fonts/](/D:/english_shorts_python_starter/fonts): Baloo 2, Bebas Neue, Fredoka, Poppins
- [Audio/General/](/D:/english_shorts_python_starter/Audio/General): shared background music
- [Audio/Diwali/](/D:/english_shorts_python_starter/Audio/Diwali): Diwali music
- [Audio/Voice/](/D:/english_shorts_python_starter/Audio/Voice): optional recorded voice clips by content type
- [Audio/TestMusic/](/D:/english_shorts_python_starter/Audio/TestMusic): test tracks

Hindi word text uses Baloo 2 and benefits from Pillow with RAQM/Devanagari shaping support. The scripts include font fallbacks for Hindi but a compatible Pillow build is preferred.

## Typical Commands

Activate the existing virtual environment in PowerShell:

```powershell
& .\.venv\Scripts\Activate.ps1
```

Install the main dependencies:

```powershell
python -m pip install -r requirements.txt
```

Run the standard pipeline, including sheet sync. Diwali is excluded and can be run separately:

```powershell
python run_all.py all
python run_all.py diwali
```

Run one content type:

```powershell
python run_all.py quiz
python run_all.py word
python run_all.py idiom
python run_all.py diwali
python run_all.py wrongright
```

Preview only one or a few rows:

```powershell
python run_all.py all --preview --limit 1
python run_all.py wrongright --preview --limit 3
python run_all.py quiz --skip-sync --limit 2 --preview
```

Refresh only local data:

```powershell
python Scripts\sync_google_sheets.py --type all
python Scripts\sync_google_sheets.py --type wrongright
```

## Daily Render and Publishing Workflow

[daily.bat](/D:/english_shorts_python_starter/daily.bat) syncs the source sheets, marks their non-empty
rows as `content created by script`, renders content with TTS, creates schedule rows for recent videos,
and appends them to the Google Sheet configured in the scheduler project's `.env`
(`GOOGLE_SHEET_TAB` defaults to `Schedule`). It validates the scheduler queue, then stops so the
video-scheduler can be run manually.

The batch file uses the `.venv` in each project. By default it expects a sibling folder named
`video-scheduler`; set `VIDEO_SCHEDULER_DIR` first if it is elsewhere. It uses the scheduler's Google
credentials and sheet configuration without changing its `.env` file. The source status is written
immediately after sync, before rendering, as requested; it indicates the rows were read, not that every
video finished rendering. Set `DAILY_DRY_RUN=1` to sync/render locally and preview the schedule plan
without writing statuses or scheduler rows. Set `RUN_VIDEO_SCHEDULER=1` only if you want the batch file
to start live publishing after the handoff.

To run the scheduler manually after the batch completes:

```powershell
Set-Location D:\video-scheduler
.\.venv\Scripts\python.exe -m video_scheduler run
```

To inspect schedule rows without writing files or contacting the publishing service:

```powershell
& .\.venv\Scripts\python.exe Scripts\make_schedule_rows.py --dry-run --max-age-hours 0
```

Run one generator directly:

```powershell
python Scripts\english_short_generator.py --input Input\Quiz\quiz_questions.csv --preview --limit 1
python Scripts\word_short_generator.py --preview --limit 3
python Scripts\idiom_short_generator.py --preview --limit 3
python Scripts\Wrong_right_short_generator.py --preview --limit 3
python Scripts\diwali\diwali_short_generator.py --preview --limit 1
```

FFmpeg must be installed and discoverable on `PATH`, or another available binary must be found through the shared executable lookup logic.

## Generated Outputs

- [Output/](/D:/english_shorts_python_starter/Output): final MP4 videos organized by content type
- [videos/](/D:/english_shorts_python_starter/videos): older/legacy quiz MP4 output
- [Testing/](/D:/english_shorts_python_starter/testing): previews, regression outputs, duration tuning, and audio experiments

Some scripts skip existing generated files when appropriate, so use `--force` where supported or delete only the specific target before regenerating.

## Tests

The test suite is [tests/test_data_source.py](/D:/english_shorts_python_starter/tests/test_data_source.py). It currently covers:

- Google Sheets URL normalization
- Branding asset lookup and animated logo frame loading
- Runner and synchronization CLI exposure of Diwali/wrong-right modes
- Preview generation for wrong/right, quiz, and Diwali
- `--limit` behavior
- Music-file discovery
- Diwali music/animation and audio-disable settings

Run tests with:

```powershell
python -m unittest discover -s tests -p "test_*.py"
```

## Multi-Platform Uploader

[AutoUploder/](/D:/english_shorts_python_starter/AutoUploder) is separate from video generation.

It uploads one MP4 to:

- YouTube using OAuth
- Facebook Page using Graph API
- Instagram Reels using a linked Instagram Business/Creator account

Setup:

1. Copy [AutoUploder/env.example](/D:/english_shorts_python_starter/AutoUploder/env.example) to `AutoUploder/.env`.
2. Fill Facebook and Instagram credentials.
3. Place YouTube `client_secret.json` in the uploader folder.
4. Install [AutoUploder/requirements.txt](/D:/english_shorts_python_starter/AutoUploder/requirements.txt).

Example:

```powershell
python AutoUploder\multi_upload.py Output\Quiz\english_quiz_001.mp4 ^
  --title "Daily English Quiz" ^
  --platforms youtube,facebook,instagram ^
  --privacy private
```

YouTube runs first for OAuth/browser login. Facebook and Instagram upload concurrently. A failure in one platform does not stop the others.

## Known Design/Project Notes

- The repository has no obvious packaging metadata or application framework; it is a collection of scripts configured by JSON.
- `English_short_generator.py` is the architectural center. Before changing another generator, inspect its shared helpers and defaults.
- Several scripts use module-level global configuration, so direct script execution is the expected pattern.
- `config.json` is large and mixes shared settings with content-specific overrides.
- `config (2).json` should be treated as a backup until a maintainer confirms which copy is canonical.
- The project contains an existing local `.venv` and generated media; these should not be included in a source handoff unless explicitly required.
- The test suite is mostly integration/CLI oriented rather than a comprehensive unit suite.
- Changes to filenames, CSV headers, branding keys, or FFmpeg/audio behavior can affect multiple generators because they import the shared engine.
