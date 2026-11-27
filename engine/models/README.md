# Bundled face models

Stillroom runs the following FP32 ONNX weights on the CPU using OpenCV. The installer bundles both models for offline use. The worker verifies each file's SHA-256 checksum before loading it.

| File | Role | Bytes | SHA-256 | Licence |
| --- | --- | ---: | --- | --- |
| face_detection_yunet_2023mar.onnx | YuNet face and five-landmark detector | 232589 | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` | MIT, see face_detection_yunet-LICENSE.txt |
| face_recognition_sface_2021dec.onnx | SFace feature extractor for aligned faces | 38696353 | `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79` | Apache 2.0, see face_recognition_sface-LICENSE.txt |

Both weights and their accompanying licence texts come from OpenCV Zoo commit `48b10fa505aeb51fbd127fc60a5c660040e823b7`. The checksums match its Git LFS object IDs. [YuNet source directory](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet) · [SFace source directory](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_recognition_sface)

The worker stores unit-length SFace vectors locally. It compares each new face to the earliest and most recent samples in each group from other photographs. A default cosine similarity of at least 0.52 and a lead of at least 0.035 over the next group are required for automatic assignment. Uncertain faces start their own unnamed groups. Group membership changes only on a new detection, a changed photograph or a manual correction.

For new or changed photos at least 768 pixels on their longest edge, the detector also examines a smaller overview to recover large foreground faces. The higher-resolution pass searches for distant faces. Completed scans, face IDs and person assignments carry forward when upgrading from version 1.0. Exact file copies reuse detections and independently editable group assignments. See [visual tagging model provenance](TAGGING.md) for the separate scene and object classifier.
