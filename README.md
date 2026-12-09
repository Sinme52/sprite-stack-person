# sprite-stack-person

## ChatGPT / Codex edition

The native-image-tool port is in [`chatgpt/sprite-stack-person/`](chatgpt/sprite-stack-person/). See its [SKILL.md](chatgpt/sprite-stack-person/SKILL.md) for the full workflow. The original Claude edition remains in `sprite-stack-person/`.

- Uses the existing ChatGPT Pose Doll skill and native image generation, following the gpt-image workflow. No image API or API key is required.
- `make_views.py` prepares staged request JSON; generate each image with the native tool, export it to a separate local file, then import it with `--stage ref|front|side|back --import-image /path/to/result.png`. The script never invokes an image generator.
- Validates the mirrored back silhouette, then builds the same slice sheet, voxel JSON and review images. Replaced inputs archive their dependent outputs.
- `none` and `simple` depth need no extra model. Detailed estimation is optional and uses cached models unless downloading is explicitly enabled.

Copy the complete `chatgpt/sprite-stack-person` folder into a project skill location such as `.agents/skills/sprite-stack-person`. Set `POSE_DOLL` if it cannot be discovered. Rendering requires Node.js, Playwright, Chromium and an environment that permits the local rendering server.

Offline integration tests: `python3 -m unittest discover -s tests -v` (Python, Pillow and numpy required). These use mannequin fixtures and do not test native image generation or live browser rendering.

---

## Claude edition

[日本語](README.ja.md)

A Claude skill that turns a character — a text description or one picture — into a voxel figure for **sprite stacking** (drawing a model as a pile of horizontal slices, each shifted up a little, so it can turn smoothly in any direction without a 3D model).

![From left: the standing reference, the posed front, right side and back views, the front and back depth maps (drawn by an earlier version; depth is now optional), and the voxel figure seen from 8 directions](docs/example-firefighter.jpg)

## How it works

Each pixel of the front picture becomes a rod through the figure, from front to back.

- The side picture's outline sets how far each rod reaches to the front and the back. Depth, if you turn it on, shapes the front and back surfaces within that (see [Depth](#depth)).
- The outline of the side picture fixes where each part sits front-to-back. Parts are paired frontmost to frontmost; but when the side picture shows a part the front picture's row does not (a lantern held up beside the head), the body keeps the body's place instead of being moved out to the lantern.
- Parts that only the side picture shows (a ponytail behind the head, a ribbon) get rods of their own from the side picture, running left to right, as long as the part is deep in that picture. A hand or lantern held out in front goes on the side of the mannequin's hand.
- Every face a picture sees is colored from the picture that faces it most squarely: faces looking forward from the front picture, faces looking sideways from the side picture (mirrored for the left). A picture's color never goes on a face it cannot see (the chest behind a hanging arm, seen from the front). The inside takes the side picture's color.
- When the arms are held in front of the body, a 3D mannequin's lines of sight keep a gap between arm and chest. This applies from the shoulders down only: a hood or hair is always bigger than the mannequin's head.
- A raised arm is cut out along the mannequin's arm, so a hand next to the hood stays a hand instead of a head-deep plate. In rows where the arm or a held lantern is in front of the face, the face is kept no further forward than the rows above it, and the arm and lantern stay in front of the face instead of joining it as one block. This also covers rows near the hand where the side picture merges a lantern with the face but the mannequin's hand is a little higher or lower.

This only works when all pictures show the same figure at the same height, width and pose. So the skill:

- draws every view with the [pose-doll](https://github.com/Sinme52/pose-doll) skill (the same mannequin pose from each side), and
- draws the back view inside the mirrored outline of the front view, then keeps the better of two by outline match.

## Install

1. Install the [gpt-image](https://github.com/Sinme52/gpt-image) and [pose-doll](https://github.com/Sinme52/pose-doll) skills, and set up pose-doll's renderer as its README says.
2. Copy the `sprite-stack-person` folder of this repository into your skills folder, for example `~/.claude/skills/sprite-stack-person`. Or download [`sprite-stack-person.zip`](sprite-stack-person.zip) (the same folder, zipped) and unzip it there.
3. You also need Python 3 with Pillow and numpy, and an OpenAI API key for gpt-image.

The skill finds the other two skills in `~/.claude/skills/`. If they are elsewhere, set `POSE_DOLL` (the pose-doll folder) and `GPT_IMAGE_SCRIPT` (the path of `gpt_image.py`).

It needs a machine that can run a headless browser, so it works in Claude Code (local or cloud), not in a claude.ai chat.

## Use

Ask Claude, for example: "Make a sprite-stacking character of a young firefighter". Or run the steps yourself.

1. Write a character file, `firefighter.json`:

   ```json
   {
     "name": "firefighter",
     "description": "a young firefighter in a red jacket with two yellow reflective stripes, dark grey trousers, black boots, a red helmet and short brown hair",
     "heads": 3.5
   }
   ```

   Use `"ref": "picture.png"` instead of `description` to start from your own front picture. Other fields: `style`, `style_image`, `pose`, `extra`, `back_note`, `quality`, and `build` (the voxel settings). See [SKILL.md](sprite-stack-person/SKILL.md).

2. Draw the pictures (about 5 images per character, low quality by default; add `--quality medium` if colors look blotchy):

   ```bash
   python3 sprite-stack-person/scripts/make_views.py firefighter.json
   ```

3. Look at them. Redraw any that went wrong, for example `--redo side,back`.

4. Build the voxels:

   ```bash
   python3 sprite-stack-person/scripts/build_voxels.py firefighter.json
   ```

Everything goes into `./sprite-stack-out/<name>/`:

| File | What it is |
|---|---|
| `slices.png` | The slices side by side, bottom layer first: the sprite-stacking sheet |
| `model.json` | The voxels, palette, and where the hands, shoulders and legs are |
| `views.png`, `turntable.png` | Front / side / top, and the stack drawn from 8 directions, to check the result |
| `front.png`, `side.png`, `back.png`, `doll/` | The pictures it was built from (`doll/` holds the mannequin's pose, depth and lines of sight) |
| `front_depth_est.png`, `back_depth_est.png` | Only with `"depth": "detailed"`: the estimated depth |

In `slices.png`, each slice is seen from above: columns are left-right as seen from the front, rows are front-back with the **front at the bottom**. Drawn unrotated, the figure faces down the screen.

## Edit by hand

Some things are easier to fix by hand than by rebuilding: a stray blob, a wrong color, an item to hold. Open the voxel editor in your browser:

```bash
python3 sprite-stack-person/scripts/edit_model.py sprite-stack-out/firefighter
```

It starts a small server on this computer only (127.0.0.1) and opens the editor. In it you can:

- cut the figure into slices from the top, the front or the right side, and move through them; draw, paint (recolor only), erase, fill, draw boxes and pick colors, with a brush size, a depth (how many slices back) and a left-right mirror
- see the stacked figure all the time, the way a game draws it, and turn it; highlight the slice or hide what is in front of it
- add another `model.json` as a part (a sword, a hat, another figure), place it (or snap it to the hands) and merge it in; the frame grows to fit
- undo and redo, change the frame size, shrink the frame to the contents

Saving rewrites the same `model.json` and redraws `slices.png`, `views.png` and `turntable.png`; the first save keeps the original as `model.orig.json`. Running `build_voxels.py` again rebuilds from the pictures and drops hand edits, so tune `build` first. `editor/editor.html` also opens without the server: load files with the open button and save by download.

## Depth

How the front and back surfaces are shaped. Set `"depth"` in the character file, or pass `--depth` to both scripts (the command line wins).

| `depth` | What it uses | Needs |
|---|---|---|
| `none` (default) | No depth: the side picture's outline and `round` alone. The mannequin still tells which of two parts in a row is in front (the front leg in a stride). | Nothing more |
| `simple` | The mannequin's depth (`doll/front.depth.png`, `doll/back.depth.png`), fitted to the character's outline. Shapes the body like the mannequin; a hood or a wide coat takes the nearest mannequin value. | Nothing more |
| `detailed` | Depth estimated from `front.png` and `back.png` by a depth model ([Depth Anything V2 Small](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf); `SPRITE_STACK_DEPTH_MODEL` picks another). Follows the drawing rather than the mannequin. | `torch` and `transformers` from PyPI (about 1 GB with what they pull in), and the model from Hugging Face (about 100 MB, downloaded to `~/.cache/huggingface` on first use) |

```bash
python3 sprite-stack-person/scripts/build_voxels.py firefighter.json --depth simple
~/.venvs/sprite-depth/bin/python sprite-stack-person/scripts/make_views.py firefighter.json --depth detailed   # writes *_depth_est.png
~/.venvs/sprite-depth/bin/python sprite-stack-person/scripts/build_voxels.py firefighter.json --depth detailed
```

For `detailed`, install the packages, preferably in a virtual environment, and run both scripts with its Python (tested with Python 3.12, torch 2.15, transformers 5.26):

```bash
python3 -m venv ~/.venvs/sprite-depth
~/.venvs/sprite-depth/bin/python -m pip install torch transformers pillow numpy
```

The first run downloads the model and takes about 40 seconds; after that it takes a few seconds per character.

Start with `none`. The side outline already fixes most of the shape; `simple` and `detailed` mostly change the curve of the chest, the face and the back. Without the packages, `detailed` prints how to install them and stops before drawing anything. No depth images are generated with GPT Image any more.

## Limits

- Made for standing humanoids. Crawling or long, low creatures need a different setup.
- One pose per model. For walking, shift the leg layers (`leg`, `split` in `model.json`) in your game.
- Image generation varies from run to run. Always look at the pictures and the previews.
- Something held in the hand that the mannequin's pose does not have (a lantern) is built from the pictures alone and comes out rough. If you can, draw the character without it (`extra`) and either attach the item in your game at `hands` in `model.json`, or list a ready-made voxel item under `props` in the character file to have the build swap it in at the hand.
- An item held out to the side (a lantern) is placed front-to-back from the side picture, row by row. Where the views do not quite agree on its height, it can come out a little split or flat.
- `"glow": "lamp"` looks for a flame: the biggest pale, warm, very bright spot. A lamp drawn without a bright core (unlit, or in flat colors) falls back to the biggest warm bright blob in the top 40% of the figure, which can be a yellow coat or a face instead. Check `lamp` in `model.json`.
- GPT Image leaves color under transparent pixels (a glowing lantern lights up the whole background). The skill clears it when it saves the pictures, and the voxel build ignores it, but pictures drawn by older versions still carry it: it shows as a colored halo if you drop the alpha channel (for example in a JPEG).

## License

MIT
