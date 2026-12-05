# 詳細な深度推定

`detailed` は画像から深度を推定する任意の工程。既定の `none`、人形深度の `simple` は追加モデルなしで使える。

必要なものはPyPIの `torch`、`transformers`（依存を含め約1 GB）と、Hugging Faceの `depth-anything/Depth-Anything-V2-Small-hf`（約100 MB）。サイズは環境で変わる。モデルは既定で `~/.cache/huggingface` に保存される。`SPRITE_STACK_DEPTH_MODEL` でモデル名を変更できる。

未導入なら、対象・配布元・容量を説明してユーザーの許可を得てから、環境で許される仮想環境に導入する。元の画像生成依頼だけを、新しい大容量ダウンロードへの許可と解釈しない。

```bash
python3 -m venv /path/to/venv
/path/to/venv/bin/python -m pip install torch transformers pillow numpy
/path/to/venv/bin/python "$SKILL/scripts/estimate_depth.py" firefighter.json
```

既定はキャッシュ済みモデルだけを使い、ネットワークを使わない。未キャッシュのモデルを取得する許可があるときだけ `--download-model` を追加する。

推定結果の `front_depth_est.png`、`back_depth_est.png` を表示し、白いほど手前で、顔・帽子・腕の奥行きが妥当か確認する。

```bash
/path/to/venv/bin/python "$SKILL/scripts/build_voxels.py" firefighter.json --depth detailed
```

画像を差し替えると古い深度は退避される。モデル変更時は `estimate_depth.py --redo` で深度を作り直す。
