---
name: sprite-stack-person
description: 人物キャラクタを、Sprite Stacking（輪切りの絵を少しずつずらして積み、立体に見せる描き方）用のボクセル人形にする。文章の説明か 1 枚の絵から、pose-doll スキルと gpt-image スキルで「前・右横・後ろの絵」をそろえて描き、それを組み立てて、輪切りの絵（slices.png）とボクセルのデータ（model.json）を書き出す。「Sprite Stacking のキャラを作って」「スプライトスタックの人物」「ボクセルの人物を絵から作って」「輪切りの絵にして」「この人を 2.5D のゲームに出したい」と言われたら使う。できた人形を手で直す編集画面（輪切りで描く・消す・塗る、別の人形や持ち物との合体、元に戻す）もある。「ボクセルを手で直したい」「model.json を編集したい」と言われたときも使う。Use this skill to turn a character (a text description or one picture) into a voxel figure for sprite stacking: it draws matched front / side / back views with the pose-doll and gpt-image skills, builds voxels from them (depth optional: none, the mannequin's, or a depth model's), and writes a slice sheet (slices.png) and voxel data (model.json). It also has a browser editor to fix a figure by hand: draw, erase and paint slice by slice from any side, merge in another model or a held item, undo and redo.
---

# sprite-stack-person：人物を Sprite Stacking 用のボクセルにする

Sprite Stacking では、立体を高さごとの輪切りの絵にして、下から順に少しずつずらして重ねて描く。
3D モデルが無くても、どの向きにも滑らかに回せる。このスキルは、人物の輪切りの絵を、絵から作る。

考え方：前の絵の 1 画素は、人物を前から後ろへ貫く 1 本の棒になる。

- 右横の絵の輪郭で、棒が前と後ろへどこまで届くか、それぞれの部分の前後の位置を決める。
- 深度を使うとき（`depth`。既定は使わない）は、その中で前と後ろの面の形を整える。
- 前半分の色は前の絵、後ろ半分の色は後ろの絵、中は横の絵から取る。
- そのあと、左右を向いた面を横の絵の色で塗る。前と後ろの絵では、そこは輪郭線なので、そのままだと横から見たときに暗い縞になる。
- 腕を体の前に出す姿では、ポーズ人形の視線で、腕と胸のすき間を空ける。
- 上げた腕は、人形の腕に沿って切り出す（頭巾の横の手が、頭と同じ厚さの板にならない）。腕や持ったランタンが顔より前にある行では、顔をその上の行より前に出さず、腕とランタンは顔とひと続きの塊にしない（横の絵でランタンが顔とくっつく行が、人形の手の高さと少しずれていても同じ）。

3 枚の絵の背丈・幅・ポーズがそろっていないと、立体は崩れる。そこで、ポーズ人形（pose-doll）で同じポーズに描かせる。
後ろの絵は、前の絵の輪郭を左右反転して渡し、その中に収めて描かせる。

## 置き場所と準備

- 以下の `$SKILL` は、この SKILL.md があるフォルダ。スクリプトはすべて `$SKILL/scripts/` にある。
- **出力は作業ディレクトリ側に作る。** スキルのフォルダには書き込まない。
  - 1 人ごとに `./sprite-stack-out/<名前>/`（環境変数 `SPRITE_STACK_OUT` で変更可）。
- 必要なもの：
  - **pose-doll スキル**と **gpt-image スキル**。どちらも同じように見つける（`~/.claude/skills/` など）。見つからないときは `POSE_DOLL`（pose-doll のフォルダ）と `GPT_IMAGE_SCRIPT`（`gpt_image.py` の場所）で指定する。
  - pose-doll の準備（Node.js と、描画用の Playwright・Chromium）。pose-doll の SKILL.md のとおりに入れる。
  - OpenAI の API キー（gpt-image スキルの決まりのとおり）。
  - Python 3、Pillow、numpy。
- **描画できない環境**（ブラウザが動かない claude.ai のチャットなど）では使えない。Claude Code での利用を案内する。

## 手順

### 1. キャラの設定ファイルを作る

作業ディレクトリに `<名前>.json` を書く。必要なのは `name` と、`description`（説明）か `ref`（絵）のどちらか。

```json
{
  "name": "firefighter",
  "description": "a young firefighter in a red jacket with two yellow reflective stripes, dark grey trousers, black boots, a red helmet and short brown hair",
  "heads": 3.5
}
```

| 項目 | 既定 | 意味 |
|---|---|---|
| `name` | （必須） | 出力のフォルダ名 |
| `description` | — | 人物の見た目（英語がよい）。`ref` が無ければ、これから立ち絵を描く |
| `ref` | — | 人物の前からの立ち絵（あれば描かずに使う）。腕を体から少し離して立つ絵がよい |
| `style` | 太めの体つき、平らな色のゲームキャラ | 画風の言葉 |
| `style_image` | — | 画風の手本の絵（`description` と一緒に渡す） |
| `heads` | 3.5 | 頭身（3〜4 はちびキャラ、7〜8 は写実的） |
| `pose` | `stand-open` | ポーズ。ファイル、このスキルの `poses/` の名前（`stand-open`：腕を下ろして少し開く、`aim-forward`：両腕を前へ伸ばす）、pose-doll の既定のポーズの名前 |
| `extra` | — | すべての向きの絵に足す言葉（持ち物を描かせない、など。ポーズと食い違わないこと） |
| `back_note` | — | 後ろの絵だけに足す言葉 |
| `quality` | `low` | 画像生成の品質（`low`、`medium`、`high`）。コマンドの `--quality` でも変えられる |
| `depth` | `none` | 深度の使い方：`none`（使わない）、`simple`（簡易：ポーズ人形の深度）、`detailed`（詳しい：深度推定のモデル）。コマンドの `--depth` でも変えられる。下の「深度」 |
| `build` | 下の表 | 組み立ての調整 |

ポーズは、腕と体の間にすき間がある姿がよい。腕が体に付いていると、腕と体が 1 枚の板になる。

### 2. 絵を作る

```bash
python3 $SKILL/scripts/make_views.py firefighter.json
```

`sprite-stack-out/firefighter/` に、次の絵ができる。1 人あたり、画像を 5 枚ほど生成する（既定は品質 low）。2 分ほどかかる。

絵は 20 ボクセルほどの幅に縮めて使うだけなので、品質は low で足りる（medium と比べて、立体の形はほぼ同じだった）。
費用の大半は、手本として渡す入力の画像で、品質を上げても下げても変わらない。色がまだらで気になるときだけ、`--quality medium`（または設定の `quality`）にする。

- `ref.png`：前からの立ち絵（`ref` を渡したときは、その写し）
- `front.png`：ポーズを取った姿を、前から
- `side.png`：同じ姿を、人物の右横から（前が右）
- `back.png`：同じ姿を、後ろから。前の輪郭に収めて描かせたものを 2 枚作り、輪郭がよく合うほうを残す（IoU を表示する）
- `doll/`：人形のポーズ、人形の深度（`front.depth.png`、`back.depth.png`）、視線の範囲（`rays.json`。部分ごと）
- `front_depth_est.png`、`back_depth_est.png`：`depth` が `detailed` のときだけ。絵から推定した深度（白いほど手前）

できている絵は作り直さない。作り直すときは `--redo side,back` のように名前を渡す。

### 3. 絵を確かめる（必ず見る）

Read で、4 枚の絵（`ref`、`front`、`side`、`back`）を見る。次のどれかがあれば、その絵を `--redo` で作り直す。

- 前・横・後ろで、別人に見える（服、髪、色、持ち物が違う）。
- 横の絵が、右横から見た姿になっていない（顔が右を向いていない）。
- 後ろの絵の輪郭の IoU が 0.9 より低い。または、前の絵には無い物（顔、胸の前の手）が描かれている。
- （`detailed` のとき）推定した深度が、白いほど手前になっていない。

### 4. 組み立てる

```bash
python3 $SKILL/scripts/build_voxels.py firefighter.json
```

同じフォルダに、次のものを書き出す。

- `model.json`：ボクセルのデータ（下の「データの形」）
- `slices.png`：輪切りの絵を、下の層から順に横へ並べたもの（Sprite Stacking の素材）
- `views.png`：前・右横・上から見た形（確かめる用）
- `turntable.png`：輪切りを積んで、8 つの向きから描いたもの（確かめる用）

### 深度（`depth`）

前と後ろの面の形の決め方。設定ファイルの `"depth"` か、`make_views.py`・`build_voxels.py` の `--depth` で選ぶ（コマンドが優先）。

| `depth` | 使うもの | 要るもの |
|---|---|---|
| `none`（既定） | 深度を使わない。横の絵の輪郭と `round` だけ。1 行に 2 つの部分があるときの前後（歩く姿の前の脚）は人形で決める | 追加なし |
| `simple`（簡易） | ポーズ人形の深度（`doll/front.depth.png`、`back.depth.png`）を、キャラの輪郭に合わせて使う。人形より外（頭巾、広がった上着）は近い値で埋める | 追加なし |
| `detailed`（詳しい） | 深度推定のモデル（既定は `depth-anything/Depth-Anything-V2-Small-hf`。`SPRITE_STACK_DEPTH_MODEL` で変更）で、`front.png`・`back.png` から推定する。`make_views.py --depth detailed` が `*_depth_est.png` を作る | PyPI の `torch` と `transformers`（一緒に入る物と合わせて 1 GB ほど）、Hugging Face のモデル（100 MB ほど、初回に `~/.cache/huggingface` へ） |

- まず `none` で作る。形の大部分は横の絵の輪郭で決まる。`simple` と `detailed` で変わるのは、主に胸・顔・背中の丸み。
- `detailed` に要るパッケージが無いと、`make_views.py` は入れ方を表示して、絵を描く前に止まる。
- 入れるときは仮想環境にする（`python3 -m venv ~/.venvs/sprite-depth` のあと `~/.venvs/sprite-depth/bin/python -m pip install torch transformers pillow numpy`）。2 つのスクリプトを、その Python で動かす。初回はモデルを落とすので 40 秒ほどかかる。
- 推定した深度（`*_depth_est.png`）を Read で見る。頭巾のふちが顔より白く（手前）、後ろの絵では前に出した腕が暗い（奥）はず。
- **パッケージやモデルは、ユーザーの許可を得てから入れる。** 何を（`torch`、`transformers`、モデル名）、どこから（PyPI、Hugging Face）、どれくらいの大きさか、を示して聞く。許可が無ければ `simple` か `none` で作る。

### 5. 見て直す

`views.png` と `turntable.png` を Read で見る。気になる所は、設定ファイルの `build` を直して、もう一度組み立てる（絵は作り直さなくてよい）。

| 項目 | 既定 | こうなったら |
|---|---|---|
| `grid` | `[40, 32, 64]` | ボクセルの枠（前後、左右、高さ）。ゲームの枠に合わせる |
| `height` | 50 | 背丈（層の数）。高くすると細かく、幅も広くなる |
| `tmin`、`tmax` | 1.5、7.0 | 薄すぎる → `tmax` を上げる。厚すぎる → 下げる |
| `recess` | 1.0 | 顔が頭巾や帽子の奥に沈んで見えない → 小さくする |
| `round` | 0.35 | 腕や体が板のよう → 小さくする（断面が丸くなる）。0 で切る |
| `loose` | true | 体の横の腕や持ち物の前後がずれる → false で、横の絵の輪郭に合わせる |
| `side_paint` | true | 左右を向いた面を、横の絵の色で塗る。横から見た色が横の絵と違いすぎる、正面のふちに変な色が出る → false（前と後ろの絵の色のまま。横から見ると輪郭線の縞が出る） |
| `side_rods` | true | 横の絵にしか見えない部分（後ろで束ねた髪、リボン）を、左右に通る棒で足す。体から離れたかけらが出る → false |
| `paint` | `facing` | `facing`：見えている面を、いちばんまっすぐ向き合う絵（前・後ろ・横）の色で塗る。`halves`：前の半分は前の絵、後ろの半分は後ろの絵の色（前の版のやり方） |
| `colors` | 40 | 色の数 |
| `glow` | `none` | 光らせる所：`eyes`（赤い目）、`eyes_y`（黄色い目）、`lava`（橙の割れ目）、`lamp`（ランタンの炎：白っぽく暖かい、とても明るい所と、そのまわりの光） |
| `squeeze` | true | 枠より幅の広い人物を、枠に収まるよう細く（前後も）する |
| `doll_arms` | true | 肩より上に上げた腕を、人形の腕に沿って切り出す。手が変な所に浮く → false |
| `doll_reach` | false | 腕をまっすぐ前へ伸ばした姿（ゾンビ）だけ true にする。腕を人形の腕に沿った丸い棒に組み直し、前から見ると手と袖口しか見えないため腕が手の幅の平たい板になるのを防ぐ。腕を曲げて胸の前に構える姿や、下ろした姿では使わない（腕が角ばる） |
| `reach_radius` | 2.3 | その腕の太さ（半径。背丈 50 層のとき。背丈に比例） |

### 持ち物を差し替える（`props`）

絵に描いた持ち物（ランタンなど）は絵だけから組むので、顔や頭巾に溶けて粗くなる。用意したボクセルの持ち物と差し替えるときは、設定ファイルに `props` を書く（`build` の外）。

```json
"props": [{"model": "lantern/model.json", "box": [[21, 26], [24, 29], [33, 43]], "hand": "right"}]
```

| 項目 | 既定 | 意味 |
|---|---|---|
| `model` | （必須） | 持ち物のボクセル（このスキルの model.json の形。設定ファイルのフォルダから） |
| `box` | 全体 | `model` から切り出す範囲 `[[x0, x1], [y0, y1], [z0, z1]]`（両端を含む）。ほかの人物の model.json から持ち物だけ取るとき |
| `hand` | `right` | 持つ手（`left`、`right`） |
| `mirror` | false | 左右を反転する（反対の手に持たせるとき） |
| `grip` | 上の端の真ん中 | 持ち物の握る所 `[x, y, z]`（`model` の中の位置） |
| `offset` | `[0, 0, -2]` | 手から握る所までのずれ（既定は手のすぐ下に下げる） |
| `clear` | 3 | 新しい持ち物のまわりで、先に取り除く幅（絵から組んだ持ち物と、その範囲の光る所）。握る所より上の手は残す |

### 6. 手で直す（ボクセルの編集画面）

組み立て直しでは直らない所（色の抜け、余計なかけら、足したい持ち物）は、ブラウザの編集画面で直す。本人が「手で直したい」「model.json を編集したい」と言ったときも、これを開く。

```bash
python3 $SKILL/scripts/edit_model.py sprite-stack-out/firefighter
```

この PC の中だけで動く小さなサーバー（127.0.0.1）が立ち上がり、ブラウザで編集画面が開く。止めるまで動き続けるので、裏で動かし、表示された URL を本人に伝える。終わったら止める。

- 輪切りを上から・前から・右横から選んで、1 枚ずつ描く。右には、ゲームと同じように輪切りを積んだ姿が常に出ていて、ドラッグで回せる。
- 道具：置く、塗る（今あるボクセルの色だけ変える）、消す、塗りつぶし、四角、スポイト。太さ、奥行き（奥へ何枚に描くか）、左右対称。
- 「部品を足す」で別の model.json を読み込み、位置を決めて合体する（はみ出たら枠を広げる）。「手の位置へ」で `hand` に合わせる。
- 元に戻す、やり直す（⌘/Ctrl+Z、⇧+⌘/Ctrl+Z）。枠の大きさの変更、中身に合わせて詰める。
- 保存すると、同じ場所の model.json を書き換え、slices.png・views.png・turntable.png も描き直す。最初の保存の前の model.json は `model.orig.json` として残す。「名前を付けて保存」は `sprite-stack-out/<名前>/model.json` に書く。

手で直したあとに `build_voxels.py` を流すと、直した所は消える（絵から組み立て直すため）。組み立ての調整を先に済ませてから、手で直す。
`--render model.json` は、ほかの方法で書き換えた model.json の絵だけを描き直す。編集画面（`editor/editor.html`）はサーバーなしでも直接開け、ファイルを開いて、ダウンロードで保存できる。

## データの形（model.json）

```text
w, h, l     枠の大きさ：前後（x）、左右（y）、高さ（z、0 が足もと）
pal         色の一覧 [r, g, b, glow]（glow = 1 は光る所）
data        base64 のバイト列。z*h*w + y*w + x 番目が、その場所の色（0 は空、n は pal[n-1]）
            x は大きいほど前、y は大きいほど人物の右手側
leg, split  左右の脚に分かれている層の数と、左右の境の y（歩くときに脚を前後にずらす用）
hands       左手・右手の位置 [x, y, z]、hand は両手の間（持ち物を付ける所）
shoulders   左肩・右肩の位置（背中側）
lamp        光る所の中心（glow が lamp のとき）
```

`slices.png` の 1 枚の輪切りは、上から見た絵。列は前から見た左右（人物の右手が左）、行は前後で、**前が下**。
回さずに描くと、人物は画面の下（手前）を向く。下の層から順に、1 層ごとに上へ少しずらして重ねる。

## 限界

- 立っている人型のための作り方。這う姿や、横に長い生き物は、そのままでは組めない。
- 1 つのポーズで 1 つの立体。歩く動きは、ゲームで脚の層（`leg`、`split`）を前後にずらして作る。
- 人形のポーズに無い手の持ち物（ランタンなど）は、絵だけから組むので粗くなる。できれば持ち物を描かせずに（`extra`）作り、`props` かゲームで `hands` の位置に付ける。
- 画像生成の出来は毎回違う。確かめる手順（3 と 5）を飛ばさない。
- 体の横に持った物（ランタンなど）は、横の絵から行ごとに前後の位置を決める。向きごとに高さがずれていると、割れたり平たくなったりする。
- `glow: lamp` は、明るい芯の無いランプ（消えている、平たい色）だと、黄色い服や顔を選ぶことがある。`model.json` の `lamp` が持ち物の所にあるか確かめる。
