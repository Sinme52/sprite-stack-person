# sprite-stack-person

[日本語](README.ja.md)

A Claude skill that turns a character — a text description or one picture — into a voxel figure for **sprite stacking** (drawing a model as a pile of horizontal slices, each shifted up a little, so it can turn smoothly in any direction without a 3D model).

![From left: the standing reference, the posed front, right side and back views, the front and back depth maps, and the voxel figure seen from 8 directions](docs/example-firefighter.jpg)

## How it works

Each pixel of the front picture becomes a rod through the figure, from front to back.

- The rod's front end comes from the front depth map, its back end from the back depth map.
- The outline of the side picture fixes where each part sits front-to-back. Parts are paired frontmost to frontmost; but when the side picture shows a part the front picture's row does not (a lantern held up beside the head), the body keeps the body's place instead of being moved out to the lantern.
- The front half is colored from the front picture, the back half from the back picture, the inside from the side picture.
- When the arms are held in front of the body, a 3D mannequin's lines of sight keep a gap between arm and chest. This applies from the shoulders down only: a hood or hair is always bigger than the mannequin's head.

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

2. Draw the pictures (7 images per character, low quality by default; add `--quality medium` if colors look blotchy):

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
| `front.png`, `side.png`, `back.png`, `*_depth.png`, `doll/` | The pictures it was built from |

In `slices.png`, each slice is seen from above: columns are left-right as seen from the front, rows are front-back with the **front at the bottom**. Drawn unrotated, the figure faces down the screen.

## Limits

- Made for standing humanoids. Crawling or long, low creatures need a different setup.
- One pose per model. For walking, shift the leg layers (`leg`, `split` in `model.json`) in your game.
- Image generation varies from run to run, and back depth maps are the least reliable. Always look at the pictures and the previews.
- An item held out to the side (a lantern) is placed front-to-back from the side picture, row by row. Where the views do not quite agree on its height, it can come out a little split or flat.
- `"glow": "lamp"` looks for a flame: the biggest pale, warm, very bright spot. A lamp drawn without a bright core (unlit, or in flat colors) falls back to the biggest warm bright blob in the top 40% of the figure, which can be a yellow coat or a face instead. Check `lamp` in `model.json`.
- GPT Image leaves color under transparent pixels (a glowing lantern lights up the whole background). The skill clears it when it saves the pictures, and the voxel build ignores it, but pictures drawn by older versions still carry it: it shows as a colored halo if you drop the alpha channel (for example in a JPEG).

## License

MIT
