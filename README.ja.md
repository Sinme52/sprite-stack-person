# sprite-stack-person

[English](README.md)

人物キャラクタを、文章の説明か 1 枚の絵から、**Sprite Stacking** 用のボクセル人形にする Claude のスキルです。Sprite Stacking は、立体を高さごとの輪切りの絵にして、1 層ごとに少しずつずらして重ねる描き方です。3D モデルが無くても、どの向きにも滑らかに回せます。

![左から：立ち絵、ポーズを取った前・右横・後ろの絵、前と後ろの深度、8 つの向きから見たボクセル人形](docs/example-firefighter.jpg)

## しくみ

前の絵の 1 画素が、人物を前から後ろへ貫く 1 本の棒になります。

- 棒の前の端は前の深度、後ろの端は後ろの深度から決めます。
- 右横の絵の輪郭で、それぞれの部分の前後の位置を決めます。いちばん前の部分どうしを順に対応させますが、前の絵のその行に無い部分（頭の横に掲げたランタンなど）が横の絵にあるときは、体を体の位置に置きます（ランタンの位置へ動かしません）。
- 前半分の色は前の絵、後ろ半分の色は後ろの絵、中は横の絵から取ります。
- 腕を体の前に出す姿では、3D のポーズ人形の視線で、腕と胸のすき間を空けます。これは肩から下だけです（頭巾や髪は、いつも人形の頭より大きいので）。

絵の背丈・幅・ポーズがそろっていないと、立体は崩れます。そこで、次のようにして絵をそろえます。

- どの向きの絵も、[pose-doll](https://github.com/Sinme52/pose-doll) スキルで、同じポーズの人形を手本に描かせます。
- 後ろの絵は、前の絵の輪郭を左右反転して渡し、その中に収めて描かせます。2 枚描かせて、輪郭のよく合うほうを残します。

## 入れ方

1. [gpt-image](https://github.com/Sinme52/gpt-image) と [pose-doll](https://github.com/Sinme52/pose-doll) のスキルを入れ、pose-doll の README のとおりに描画の準備をします。
2. このリポジトリの `sprite-stack-person` フォルダを、スキルのフォルダ（例：`~/.claude/skills/sprite-stack-person`）に写します。同じフォルダを zip にした [`sprite-stack-person.zip`](sprite-stack-person.zip) を落として、そこに展開してもかまいません。
3. Python 3（Pillow と numpy）と、gpt-image 用の OpenAI の API キーも要ります。

ほかの 2 つのスキルは `~/.claude/skills/` から探します。別の場所にあるときは、`POSE_DOLL`（pose-doll のフォルダ）と `GPT_IMAGE_SCRIPT`（`gpt_image.py` の場所）で指定します。

ブラウザを動かせる環境が要るので、Claude Code（手元かクラウド）で使えます。claude.ai のチャットでは使えません。

## 使い方

Claude に「若い消防士を Sprite Stacking のキャラにして」のように頼みます。自分で手順を進めることもできます。

1. キャラの設定ファイル `firefighter.json` を書きます。

   ```json
   {
     "name": "firefighter",
     "description": "a young firefighter in a red jacket with two yellow reflective stripes, dark grey trousers, black boots, a red helmet and short brown hair",
     "heads": 3.5
   }
   ```

   自分の絵から始めるときは、`description` の代わりに `"ref": "picture.png"` を書きます。ほかの項目（`style`、`style_image`、`pose`、`extra`、`back_note`、`quality`、組み立ての調整の `build`）は [SKILL.md](sprite-stack-person/SKILL.md) にあります。

2. 絵を作ります（1 人あたり 7 枚。既定は品質 low。色がまだらで気になるときは `--quality medium` を足します）。

   ```bash
   python3 sprite-stack-person/scripts/make_views.py firefighter.json
   ```

3. 絵を見て、おかしい物は作り直します（例：`--redo side,back`）。

4. ボクセルを組み立てます。

   ```bash
   python3 sprite-stack-person/scripts/build_voxels.py firefighter.json
   ```

出力は `./sprite-stack-out/<名前>/` にできます。

| ファイル | 中身 |
|---|---|
| `slices.png` | 輪切りの絵を、下の層から順に横へ並べたもの（Sprite Stacking の素材） |
| `model.json` | ボクセル、色の一覧、手・肩・脚の位置 |
| `views.png`、`turntable.png` | 前・横・上から見た形と、積んだ輪切りを 8 つの向きから描いたもの（確かめる用） |
| `front.png`、`side.png`、`back.png`、`*_depth.png`、`doll/` | 組み立てのもとにした絵 |

`slices.png` の 1 枚の輪切りは、上から見た絵です。列は前から見た左右、行は前後で、**前が下**です。回さずに描くと、人物は画面の下（手前）を向きます。

## 限界

- 立っている人型のための作り方です。這う姿や、横に長い生き物には、別の準備が要ります。
- 1 つのポーズで 1 つの立体です。歩く動きは、ゲームで脚の層（`model.json` の `leg`、`split`）を前後にずらして作ります。
- 画像生成の出来は毎回違い、後ろの深度がいちばん不安定です。絵と確認用の画像は、必ず見て確かめてください。
- 体の横に持った物（ランタンなど）の前後の位置は、横の絵から行ごとに決めます。絵の向きごとに高さが少しずれていると、持ち物が割れたり平たくなったりします。
- `"glow": "lamp"` は炎を探します（白っぽく、暖かい色で、とても明るい所のうち、いちばん大きいもの）。明るい芯の無いランプ（消えている、平たい色で描いた）では、上 40% でいちばん大きい暖かく明るい塊を選ぶので、黄色い服や顔が選ばれることがあります。`model.json` の `lamp` を確かめてください。
- GPT Image は、透明な所にも色を残します（光るランタンの光が背景全体に広がる）。絵を保存するときに消し、組み立てでも無視しますが、前の版で描いた絵には残っています。アルファを捨てると（JPEG にするなど）、色の輪に見えます。

## ライセンス

MIT
