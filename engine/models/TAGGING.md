# Offline visual tags

Stillroom bundles the image encoder from Wu et al.'s TinyCLIP ViT-8M/16, trained on YFCC15M. The authors list the model under the MIT licence. The accompanying `TinyCLIP-LICENSE.txt` is the licence from their TinyCLIP source directory at commit `4a13c4091e78f9abd2160e7e01c02e48c1cf8fb9`. [Authors' model card](https://huggingface.co/wkcn/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M) · [Upstream licence](https://github.com/microsoft/Cream/blob/4a13c4091e78f9abd2160e7e01c02e48c1cf8fb9/TinyCLIP/LICENSE)

The distribution uses the ONNX Community unsigned 8-bit conversion, revision `9463a9c508a344c837ffefe9d724f3827bf2dc79`. Its `onnx/model_uint8.onnx` weighs 24,281,512 bytes and has SHA-256 `10921310ddef06557ec1598d1260470a0a4db53f70ffe0deb60b946dcad6d27a`. The accompanying `tokenizer.json` has SHA-256 `6d9109cc838977f3ca94a379eec36aecc7c807e1785cd729660ca2fc0171fb35`. [Pinned ONNX and tokenizer](https://huggingface.co/onnx-community/TinyCLIP-ViT-8M-16-Text-3M-YFCC15M-ONNX/tree/9463a9c508a344c837ffefe9d724f3827bf2dc79)

## Preparation

`scripts/prepare-tag-model.py` extracts the vision subgraph and computes reference embeddings for 44 searchable labels and five control concepts. It averages several normalised text descriptions per label. Preparation used Python 3.11, ONNX 1.19.1, ONNX Runtime 1.23.2, Tokenizers 0.22.1 and NumPy 2.4.6. The worker uses ONNX Runtime's CPU provider and the pinned outputs below. All model files ship in the installer.

| Runtime file | Bytes | SHA-256 |
| --- | ---: | --- |
| tinyclip-vision-u8.onnx | 8,925,132 | `6754f6fa9e4fe4d636c8071b1093c1858e59240af43020d1e2be79fe0d87ee11` |
| tinyclip-prompts.npy | 100,480 | `8afbecbc8049faf7b85290dfd35959716d02529480598e7a8efd26375b5d3d8e` |
| tinyclip-labels.json | 692 | `16133a59067df7dcaf0378afc3f7a2ac4b007c372ff91ee6878e91b233252bad` |

The worker centre-crops each upright image to 224 × 224 pixels and applies the model's channel normalisation. It compares the output to the stored label vectors. Thresholds allow several relevant tags or an empty result. The reported score measures cosine similarity and has no probability calibration. Holiday is explicitly marked as an inferred context. A photo can resemble a resort scene regardless of whether its owner was travelling.

Results are cached by the original file's full content digest and the tagging revision. Repeated imports and exact copies share the classification.
