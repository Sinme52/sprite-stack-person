---
name: sprite-stack-person
description: 人物の説明や画像からSprite Stacking用のボクセル人形を作る。Pose Dollで同じポーズの前・右横・後ろを描画し、ChatGPT/Codex内蔵の画像生成でキャラ画像をそろえ、輪切り画像slices.pngとmodel.jsonを出力する。「スプライトスタックの人物」「このキャラを2.5Dのゲームに出したい」「人物を輪切り画像にして」と頼まれたときに使う。できた人形を手で直すブラウザの編集画面もあり、「ボクセルを手で直したい」「model.jsonを編集したい」ときにも使う。
---

# 人物をSprite Stacking用のボクセルにする

人物の前・右横・後ろの画像からボクセルを組み立てる。画像の外見はキャラ参照、ポーズとカメラはPose Dollから取る。前後の画像の輪郭をそろえ、横の輪郭で厚みを決める。

## 環境を確認する

- `$SKILL` はこのSKILL.mdのあるフォルダ。実際の配置から解決し、作業ディレクトリからコマンドを実行する。
- Python 3.9以上、Pillow、numpy、Node.js 20以上、Pose DollとそのPlaywright・Chromiumを使う。Pose DollのSKILL.mdを読み、既存環境を使う。
- `pose-doll_dir()` は作業ディレクトリと親の `.agents/skills/`、`.codex/skills/`、`pose-doll/build/chatgpt/pose-doll/`（pose-dollリポジトリで組み立てたChatGPT版）、個人スキルを探す。同梱のポーズやポーズJSONを使う組み立て直し（`build_voxels.py`、`estimate_depth.py`）はPose Dollなしで動く。見つからなければ `POSE_DOLL` にスキルの絶対パスを指定する。`POSE_DOLL_PLAYWRIGHT` はPlaywrightを導入済みのフォルダ。
- 既存のgpt-imageスキルがあれば読み、その内蔵画像生成の手順に従う。画像API、APIキー、`gpt_image.py` は使わない。内蔵ツールがなければ理由を伝え、作成できた参照素材と依頼JSONを渡す。
- ブラウザやローカルサーバーが実行環境で禁止されていたら、その制約を伝える。描画済みとは報告しない。
- 出力は `./sprite-stack-out/<name>/`。変更には `SPRITE_STACK_OUT` を使う。スキルのフォルダに出力や依存パッケージを書かない。

## 1. キャラ設定を作る

作業ディレクトリにJSONを書く。画像の相対パスはこのJSONのある場所を基準とする。

```json
{
  "name": "firefighter",
  "description": "a young firefighter in a red jacket with yellow reflective stripes, dark trousers, black boots and a red helmet",
  "heads": 3.5,
  "pose": "stand-open",
  "depth": "none"
}
```

既存の透明な全身正面画像を使う場合は `description` の代わりに `"ref": "/absolute/path/hero.png"` を渡す。腕と体の間にすき間がある立ち絵がよい。`style_image` は画風のみの参照。`style`、`extra`、`back_note` で画風や持ち物を補足できる。`pose` は同梱の `stand-open`・`aim-forward`、Pose Dollのプリセット、またはポーズJSON。

内蔵ツールに存在しない `quality`、モデルID、解像度オプションを仮定しない。この版では `quality` の設定を受け付けない。画角はプロンプトで指示する。

## 2. 画像を順番にそろえる

```bash
python3 "$SKILL/scripts/make_views.py" firefighter.json
```

このコマンドは画像生成を呼ばない。最初に不足する画像用の `requests/<stage>.json` を出力する。`ref → front → side → back` の順で進む。既存の `ref` はコピーされる。

1. 出力の `stage`、`input_roles`、`warnings` と依頼JSONを読む。参照画像をすべて画像表示ツールで見て、左右、カメラ、体勢を確かめる。
2. 現在の内蔵画像生成ツールの仕様を確認し、JSONの `tool_args` を渡して1枚生成する。画像1は外見、画像2はポーズ。横向きの画像3は採用済み正面の外見、後ろ向きの画像3は正面を反転した輪郭。人形の色や球関節はコピーさせない。
3. 透過オプションを有効にする。新規生成では参照画像オプションを省略する。ローカルパスと最近の会話画像数の両方を同時に指定しない。別環境のツールなら、参照画像を正式な受け渡し方法で転送し、パスを更新する。
4. 生成結果を目視確認する。この依頼では後続のボクセル計算に画像ファイルが必要なので、ツールのローカル出力・正式なエクスポート・返された画像データを使い、別名のローカルPNGとして保存する。画面のスクリーンショットで代用しない。画像をファイルにできない場合は、画像生成までの完了範囲と不足する受け渡しを伝える。
5. 次の形式で取り込む。これは元画像を変更せずに採用用コピーを作り、次の依頼を出力する。

```bash
python3 "$SKILL/scripts/make_views.py" firefighter.json \
  --stage ref --import-image /absolute/path/generated-ref.png
```

以降は実際の段階に合わせて `--stage front`、`side`、`back` を使う。`save_as` は採用先を示す情報で、画像生成ツールの引数ではない。生成元は採用先と別のファイルにする。

- 前・横・後ろで服、髪、色、頭身、持ち物をそろえる。
- 右横は顔が画面右を向く。
- 後ろは髪・服の背面を描き、胸の前に隠れる手や顔を描かない。
- 後ろの輪郭IoUが0.9未満なら `status: redo_back` になる。画像を見て、依頼を調整し、後ろだけ作り直す。IoUを通過しても外見やポーズの目視確認を省略しない。

```bash
python3 "$SKILL/scripts/make_views.py" firefighter.json --redo back
```

取り込んだ画像の差し替えや `--redo` は、影響する画像と組み立て結果を `archive/` に退避する。正面を差し替えたら横・後ろを再生成する。キャラ設定・ポーズ・入力参照を変えたら `--restart` で前の一式を退避する。`build` や `depth` の変更では画像を作り直さない。途中で止まっても同じコマンドで再開する。

## 3. ボクセルを組み立てる

4枚を目視確認し、`status: ready` になったら実行する。

```bash
python3 "$SKILL/scripts/build_voxels.py" firefighter.json
```

出力の `views.png` と `turntable.png` を開く。顔の向き、腕と胸のすき間、手足、持ち物を確認する。厚みや枠の調整なら設定の `build` を直して再実行する。設定項目とデータ形式は [voxel-format.md](references/voxel-format.md) を読む。

| 出力 | 内容 |
|---|---|
| `model.json` | パレット・ボクセル・手や肩の位置 |
| `slices.png` | 高さごとの輪切りを下層から横に並べたPNG |
| `views.png` | 正面・右横・上から見た形 |
| `turntable.png` | 輪切りを積んだ8方向のプレビュー |
| `doll/` | 同ポーズの3方向、前後の深度、視線の範囲 |
| `review.json` | 輪郭IoUと目視確認対象 |

画像生成結果はツールの正式な表示方法で返す。PNG・JSONなどの成果物の保存と共有には実行環境の手順を使う。画像生成・描画・組み立てのどこまで検証できたかを区別して報告する。

## 4. 手で直す

組み立て直しでは直らない所は、ブラウザの編集画面で直す。本人が「手で直したい」「model.json を編集したい」と言ったときも開く。

```bash
python3 "$SKILL/scripts/edit_model.py" sprite-stack-out/firefighter
```

127.0.0.1 だけで動くサーバーが立ち上がり、ブラウザで編集画面が開く。裏で動かし、表示されたURLを本人に伝え、終わったら止める。

- 上から・前から・右横からの輪切りを1枚ずつ編集する（置く・塗る・消す・塗りつぶし・四角・スポイト、太さ、奥行き、左右対称）。積んだ姿は右に常に出て、回せる。
- 「部品を足す」で別のmodel.jsonを合体する。元に戻す・やり直す、枠の大きさの変更もできる。
- 保存すると同じmodel.jsonを書き換え、slices.png・views.png・turntable.pngも描き直す。最初の元は `model.orig.json` に残る。
- このあと `build_voxels.py` を流すと手で直した所は消える。組み立ての調整を先に済ませる。

## 深度を選ぶ

まず `none` で作る。横の輪郭と断面の丸みが形の大部分を決める。`simple` は描画済み人形の深度で顔・胸・背中の丸みを調整する。どちらも深度推定モデルは不要。

```bash
python3 "$SKILL/scripts/build_voxels.py" firefighter.json --depth simple
```

`detailed` を使うときだけ [detailed-depth.md](references/detailed-depth.md) を読み、追加パッケージとモデルを確認する。

立っている人型が対象。這う姿や横長の生き物、画像ごとに位置の違う持ち物は崩れやすい。持ち物を描かせず、ゲームで `hands` に取り付ける方法も検討する。
