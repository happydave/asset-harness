# Findings: Aldmark music videos — three songs, stills only

**Date:** 2026-10-23
**Track:** music-video
**Verdict:** works; the owner's review is open

## Goal

First lyric-driven cuts for the accepted Aldmark songs (aldmark WI 2472): *Die Feuerkette* and *Namen
im Stein* (German) and *Doon in the Deep* (English), through `run_brief.py` in provisional mode.

## Tooling

- `run_brief.py`, driven by `prototypes/outputs/aldmark/aldmark_videos.py`, which copies the accepted
  takes into the run's `song/` folder (the song stage reuses them) and aligns a non-English song
  through `align_lang.py`, a wrapper that sets WhisperX's language and model (`small`). The aligner
  hard-codes `small.en` and language `en` (asset-harness WI 2462 now covers both stages).
- Stills: Z-Image base, 3 candidates per shot, machine-provisional picks. Ken Burns on every shot.
- **No Wan clips.** A Wan job requires a ComfyUI restart on `ai2` before the next Z-Image or ACE-Step
  batch, and the `notdave` account cannot restart the service (it runs as `dave`); a clip left
  overnight would slow other sessions' jobs until the owner restarts it.

## Licensing (commercial / redistribution)

| Artifact | License | Commercial? | Redistribute? | Source |
|----------|---------|-------------|---------------|--------|
| ACE-Step 1.5 weights | MIT | yes | yes | ACE-Step repository `LICENSE` |
| Z-Image base | Apache-2.0 | yes | yes | model card |

- **Vocal flag:** yes. **Intended use:** standalone media artifact, unpublished.

| Check | Gate | Outcome |
|---|---|---|
| Lyric originality | lyrics | pass (song findings 2026-10-22) |
| Voice likeness | candidate-pick | pass (the owner's listen, 2026-10-23) |
| Melodic familiarity | candidate-pick | pass (the owner's listen, 2026-10-23) |
| Prompt hygiene (shots) | shot-list | pass: the 36 shot prompts and 3 style strings name no franchise, character, artist or song |

## Hardware

Stills on `ai2` R9700 (claim `wi-2472-20261023-0201`, cores 16–19 and the GPU); alignment and renders
on `ai` cores 0–7 (claim `wi-2472-20261023-0159`). Both released.

## Inputs

Briefs in `prototypes/outputs/aldmark/briefs/`: 12, 11 and 13 shots; still seeds 41–43.

## Result

| Video | Length | Alignment | Stills |
|---|---|---|---|
| Die Feuerkette | 165 s | 20 high / 3 low of 23 (`de`) | 36 |
| Namen im Stein | 190 s | 20 high / 1 low of 21 (`de`) | 33 |
| Doon in the Deep | 180 s | 27 high / 0 low of 27 (`en`) | 39 |

German alignment works through the wrapper; the low lines are the parenthesised backing line and two
chorus lines in *Die Feuerkette*, and the whispered names in *Namen im Stein*.

Looked at by eye on a labelled contact sheet per video (`watch/*.shots.png`): a consistent painterly
style, no hallucinated title text. Weak drafts the owner may re-pick: *Die Feuerkette* shot 8 (the
"sea of darkness" drawn as a literal sea) and shot 10 (a burning town, not beacons on the peaks);
*Namen im Stein* shot 8 (the ghost soldiers solid, not spectral); *Doon in the Deep* shot 7 (grinning,
cartoonish dwarves) and shot 8 (the veteran reads as a human sage). Carved names are the model's
pseudo-lettering throughout, as expected.

**A comma in a section tag** (`[bridge - spoken, low]`) is not matched by `timeline.SECTION_RE`, so the
tag became a lyric line and the run stopped on a line-count mismatch (28 against 27) before any still
was made. The brief's sheet and the song book now read `[bridge - spoken low]`; the generated song is
unchanged.

## Next

- The owner watches the cuts and re-picks stills (`repick.py pick <manifest> --shot N --to <asset>
  --by owner`, then `aldmark_videos.py <song>` resumes and re-renders).
- A Wan hero clip per song once the owner can restart ComfyUI after it.

## Addendum: shot 0 re-prompt and the chained-clip test (2026-10-23)

**Shot 0 of Die Feuerkette** drew seven towers in a row; beacon towers stood miles apart, so the owner
asked for one in view, or one near and one far. Re-prompted to one tower with the next as a speck on
a far peak, 5 candidates; all five show that composition. The owner picked seed 41 (`repick.py`, by
owner).

**Chained Wan clips** (`chain_clip.py`, 1280×720 × 97 f per link, 16 fps, default cleanup without
sharpen or grade), from the chosen stills of shot 1 (beacon, 3 links, 18.2 s for a 13.3 s window) and
shot 3 (horde, 2 links, 12.1 s for a 9.2 s window):

- **Cost:** 34.7 min for 3 links and 22.5 min for 2, **about 11.5 min a link** on the R9700,
  below the skill's 791 s figure.
- **Seam gate failed on every seam, on acuity only:** −14.0% and −14.9% (beacon), −21.8% (horde),
  limit ±10%; continuity SSIM passed on all three. By eye, the frames either side of a seam are
  continuous in content and colour; the frame after is softer in fine texture (rock, crowd).
- **No drift** across either clip, sampled at start, middle and end: the scene, the watchman and the
  fortress hold; fire, sparks, torches and the crowd move.
- A test cut (`watch/Die Feuerkette - animated test (shots 1 and 3).mp4`) puts both clips in place
  of their stills from a copy of the manifest with the two shots' candidate lists cleared, since a
  manifest refuses a promoted asset that is not its chosen candidate.
- ComfyUI on `ai2` restarted by `notdave` after the Wan jobs (ops WI 2473).

**Full animation at this recipe:** 106 links across the three videos (32, 37, 37), about 20 h of GPU.
