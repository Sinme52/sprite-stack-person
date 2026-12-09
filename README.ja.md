# sprite-stack-person

[English](README.md)

## ChatGPT / Codex版

ChatGPT向けの移植版は [`chatgpt/sprite-stack-person/`](chatgpt/sprite-stack-person/) にあります。使い方は [ChatGPT版SKILL.md](chatgpt/sprite-stack-person/SKILL.md) を参照してください。元のClaude版は引き続き `sprite-stack-person/` にあります。

- 既存のChatGPT版Pose Dollと内蔵画像生成（gpt-imageの手順）を使います。画像APIやAPIキーは不要です。
- `make_views.py` が画像生成用の依頼JSONを出し、内蔵ツールで生成した画像を `--stage ref|front|side|back --import-image /path/to/result.png` で順に取り込みます。スクリプト自体は画像生成を呼びません。
- 後ろの輪郭を検査し、`build_voxels.py` で従来と同じ `slices.png`・`model.json` と確認画像を出力します。
- 画像の差し替え時は依存する古い結果を退避します。深度は `none` / `simple` が追加モデルなしで使えます。

スキルとして配置する場合は `chatgpt/sprite-stack-person` フォルダ一式をプロジェクトの `.agents/skills/sprite-stack-person` などへコピーしてください。Pose Dollの場所を自動検出できなければ `POSE_DOLL` で指定します。Node.js・Playwright・Chromiumと、ローカル描画を許可する実行環境が必要です。

オフラインの処理テスト: `python3 -m unittest discover -s tests -v`（Python、Pillow、numpyが必要）。描画素材には検証用データを使い、画像生成・ブラウザの実描画はこのテストに含みません。

---

## Claude版

人物キャラクタを、文章の説明か 1 枚の絵から、**Sprite Stacking** 用のボクセル人形にする Claude のスキルです。Sprite Stacking は、立体を高さごとの輪切りの絵にして、1 層ごとに少しずつずらして重ねる描き方です。3D モデルが無くても、どの向きにも滑らかに回せます。

![左から：立ち絵、ポーズを取った前・右横・後ろの絵、前と後ろの深度（前の版で描いたもの。いまの深度は選んで使う）、8 つの向きから見たボクセル人形](docs/example-firefighter.jpg)

## しくみ

前の絵の 1 画素が、人物を前から後ろへ貫く 1 本の棒になります。

- 棒が前と後ろへどこまで届くかは、右横の絵の輪郭で決めます。深度を使うときは、その中で前と後ろの面の形を深度で整えます（[深度](#深度)）。
- 右横の絵の輪郭で、それぞれの部分の前後の位置を決めます。いちばん前の部分どうしを順に対応させますが、前の絵のその行に無い部分（頭の横に掲げたランタンなど）が横の絵にあるときは、体を体の位置に置きます（ランタンの位置へ動かしません）。
- 横の絵にしか見えない部分（後ろで束ねた髪、リボン）は、横の絵から左右に通る棒を立てて足します。棒の長さは、横の絵でのその部分の奥行きと同じにします。前に掲げた手やランタンは、人形の手のある側に置きます。
- 見えている面は、その面といちばんまっすぐ向き合う絵の色で塗ります。前を向いた面は前の絵、横を向いた面は横の絵（左は横の絵を反転）の色です。その絵から見えない面（前から見て、下ろした腕の奥の胸）には、その絵の色を使いません。中は横の絵の色です。
- 腕を体の前に出す姿では、3D のポーズ人形の視線で、腕と胸のすき間を空けます。これは肩から下だけです（頭巾や髪は、いつも人形の頭より大きいので）。
- 上げた腕は、人形の腕に沿って切り出します。頭巾の横の手が、頭と同じ厚さの板になりません。腕や持ったランタンが顔より前にある行では、顔をその上の行より前に出さず、腕とランタンは顔とひと続きの塊にせず顔の前に置きます。横の絵でランタンが顔とくっついて見える行が、人形の手の高さと少しずれていても同じです。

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

2. 絵を作ります（1 人あたり 5 枚ほど。既定は品質 low。色がまだらで気になるときは `--quality medium` を足します）。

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
| `front.png`、`side.png`、`back.png`、`doll/` | 組み立てのもとにした絵（`doll/` は人形のポーズ、深度、視線の範囲） |
| `front_depth_est.png`、`back_depth_est.png` | `"depth": "detailed"` のときだけ。推定した深度 |

`slices.png` の 1 枚の輪切りは、上から見た絵です。列は前から見た左右、行は前後で、**前が下**です。回さずに描くと、人物は画面の下（手前）を向きます。

## 手で直す

組み立て直すより、手で直したほうが早い所もあります（余計なかけら、色の違い、持たせたい物）。ブラウザでボクセルの編集画面を開きます。

```bash
python3 sprite-stack-person/scripts/edit_model.py sprite-stack-out/firefighter
```

この PC の中だけで動く小さなサーバー（127.0.0.1）が立ち上がり、編集画面が開きます。できること：

- 上から・前から・右横からの輪切りを選び、層を移しながら、置く・塗る（色だけ変える）・消す・塗りつぶし・四角・スポイトで直す。太さ、奥行き（奥へ何枚に描くか）、左右対称も選べます
- ゲームと同じように輪切りを積んだ姿を常に表示し、回して見る。今の断面を強調したり、断面より手前を隠したりできます
- 別の `model.json`（剣、帽子、別の人物など）を部品として読み込み、位置を決めて（手の位置にも合わせられます）合体する。はみ出たら枠を広げます
- 元に戻す・やり直す、枠の大きさの変更、中身に合わせて枠を詰める

保存すると同じ `model.json` を書き換え、`slices.png`・`views.png`・`turntable.png` も描き直します。最初の保存の前の物は `model.orig.json` として残ります。`build_voxels.py` を流し直すと絵から組み立て直すので、手で直した所は消えます。`build` の調整を先に済ませてください。`editor/editor.html` はサーバーなしでも開け、ファイルを開いてダウンロードで保存できます。

## 深度

前と後ろの面の形の決め方です。設定ファイルの `"depth"` か、2 つのスクリプトの `--depth` で選びます（コマンドのほうが優先）。

| `depth` | 使うもの | 要るもの |
|---|---|---|
| `none`（既定） | 深度を使いません。横の絵の輪郭と `round` だけで形を決めます。1 つの行に 2 つの部分があるとき、どちらが前か（歩く姿の前の脚）は人形で決めます。 | 追加なし |
| `simple`（簡易） | ポーズ人形の深度（`doll/front.depth.png`、`doll/back.depth.png`）を、キャラの輪郭に合わせて使います。体は人形の形に沿います。人形より外の所（頭巾、広がった上着）は、いちばん近い人形の値を使います。 | 追加なし |
| `detailed`（詳しい） | 深度推定のモデル（[Depth Anything V2 Small](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf)。`SPRITE_STACK_DEPTH_MODEL` で別のモデルも可）で、`front.png` と `back.png` から深度を推定します。人形ではなく、絵に沿います。 | PyPI の `torch` と `transformers`（一緒に入る物を合わせて 1 GB ほど）と、Hugging Face のモデル（100 MB ほど。初回に `~/.cache/huggingface` へ落とします） |

```bash
python3 sprite-stack-person/scripts/build_voxels.py firefighter.json --depth simple
~/.venvs/sprite-depth/bin/python sprite-stack-person/scripts/make_views.py firefighter.json --depth detailed   # *_depth_est.png を作る
~/.venvs/sprite-depth/bin/python sprite-stack-person/scripts/build_voxels.py firefighter.json --depth detailed
```

`detailed` のパッケージは、仮想環境に入れて、2 つのスクリプトをその Python で動かすのがおすすめです（Python 3.12、torch 2.15、transformers 5.26 で確かめました）。

```bash
python3 -m venv ~/.venvs/sprite-depth
~/.venvs/sprite-depth/bin/python -m pip install torch transformers pillow numpy
```

初回はモデルを落とすので 40 秒ほど、2 回目からは 1 人数秒です。

まずは `none` で作ってください。形の大部分は横の絵の輪郭で決まり、`simple` と `detailed` で変わるのは、主に胸・顔・背中の丸みです。パッケージが無いとき、`detailed` は入れ方を表示して、絵を描く前に止まります。GPT Image で深度の絵を描くことは、もうしません。

## 限界

- 立っている人型のための作り方です。這う姿や、横に長い生き物には、別の準備が要ります。
- 1 つのポーズで 1 つの立体です。歩く動きは、ゲームで脚の層（`model.json` の `leg`、`split`）を前後にずらして作ります。
- 画像生成の出来は毎回違います。絵と確認用の画像は、必ず見て確かめてください。
- 人形のポーズに無い手の持ち物（ランタンなど）は、絵だけから組むので粗くなります。できれば持ち物を描かせずに（`extra`）作り、ゲームで `model.json` の `hands` の位置に付けるか、用意したボクセルの持ち物を設定ファイルの `props` に書いて、組み立てで手に付け替えてください。
- 体の横に持った物（ランタンなど）の前後の位置は、横の絵から行ごとに決めます。絵の向きごとに高さが少しずれていると、持ち物が割れたり平たくなったりします。
- `"glow": "lamp"` は炎を探します（白っぽく、暖かい色で、とても明るい所のうち、いちばん大きいもの）。明るい芯の無いランプ（消えている、平たい色で描いた）では、上 40% でいちばん大きい暖かく明るい塊を選ぶので、黄色い服や顔が選ばれることがあります。`model.json` の `lamp` を確かめてください。
- GPT Image は、透明な所にも色を残します（光るランタンの光が背景全体に広がる）。絵を保存するときに消し、組み立てでも無視しますが、前の版で描いた絵には残っています。アルファを捨てると（JPEG にするなど）、色の輪に見えます。

## ライセンス

MIT
