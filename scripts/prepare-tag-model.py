"""Developer-only preparation of TinyCLIP's offline vision tower and photo vocabulary.

Usage: python prepare-tag-model.py path/to/model_uint8.onnx path/to/tokenizer.json output_dir
Source revisions and file hashes are in engine/models/TAGGING.md.
"""

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from tokenizers import Tokenizer


# Multiple descriptions cover the different ways a subject can occur in a photo.
PROMPTS = {
    "Beach": [
        "a sandy beach at the seaside",
        "the beach with sand and surf",
        "a pebble beach beside the sea",
    ],
    "Coast": [
        "the coastline and ocean seen from a coastal path",
        "a rocky coast with sea cliffs",
        "coastal scenery and sea",
    ],
    "Sunshine": [
        "bright warm sunshine on a sunny summer day",
        "a landscape bathed in direct sunlight with a clear blue sky",
        "sunbeams shining in a sunny sky",
    ],
    "Sunset": [
        "a sunset filling the sky with orange and pink light",
        "the sun setting on the horizon",
    ],
    "Snow": ["a snowy winter scene", "fresh snow covering the ground and trees"],
    "Rain": ["rain falling on a wet street", "a rainy day with puddles and umbrellas"],
    "Football": [
        "a game of association football on a grass pitch",
        "soccer players kicking a soccer ball",
        "a soccer ball on a football pitch",
    ],
    "Basketball": ["a basketball match on a basketball court", "basketball hoop and players"],
    "Tennis": ["playing tennis with a racket on a tennis court", "a tennis ball and racket"],
    "Cycling": ["a person riding a bicycle", "a cyclist with a bicycle"],
    "Skiing": ["skiers descending a ski slope", "skiing on snow"],
    "Swimming": ["people swimming in the water", "swimmers in a swimming pool"],
    "Boats": ["a boat sailing on water", "sailboats and fishing boats in the harbour"],
    "Holiday": [
        "a tropical holiday resort with sun loungers and parasols on the beach",
        "suitcases and tourists on a sightseeing vacation",
        "a beach holiday at a seaside hotel resort",
    ],
    "Mountains": ["a mountain range outdoors", "high mountain peaks"],
    "Forest": ["a forest full of trees", "woodland and green leaves"],
    "Countryside": [
        "a rural countryside landscape with fields",
        "rolling farmland and grassy meadows",
    ],
    "Flowers": ["a close-up photograph of flowers", "flowers blooming in a garden or bouquet"],
    "Plants": ["a close-up of green plants and foliage", "green leafy plants and ferns"],
    "Lake": ["a calm freshwater lake with trees around the shore", "a lakeside view"],
    "River": ["a river flowing through the countryside", "a stream of running water"],
    "Waterfall": ["a waterfall cascading over a cliff", "a waterfall in the forest"],
    "City": ["a busy city street with buildings", "an urban skyline with tall buildings"],
    "Village": ["a village street with old cottages", "a quiet village with small houses"],
    "Architecture": [
        "a photograph of notable architecture",
        "the exterior facade of an impressive building",
    ],
    "Food": ["a meal served on a plate", "a close-up photograph of food on the table"],
    "Coffee": ["a cup of coffee at a cafe", "a cup of cappuccino or espresso"],
    "Market": [
        "a market with outdoor stalls selling food",
        "a farmers market with fruit and vegetables",
    ],
    "Dogs": ["a pet dog", "a photograph of a dog or puppy"],
    "Cats": ["a pet cat", "a photograph of a cat or kitten"],
    "Birds": ["a bird in the wild", "a photograph of birds"],
    "Horses": ["a horse", "horses outdoors in a field"],
    "Portrait": ["a close-up portrait photograph of a person", "a head and shoulders portrait"],
    "Group photo": [
        "a posed group photo of several people",
        "a group of friends posing together for the camera",
    ],
    "Concert": [
        "a live concert with musicians on stage",
        "a band performing on a brightly lit stage",
    ],
    "Wedding": [
        "a wedding ceremony with the couple in wedding clothes",
        "a bride and groom at their wedding",
    ],
    "Birthday": [
        "a birthday cake with lit candles at a birthday party",
        "a birthday celebration with cake and balloons",
    ],
    "Vehicles": ["a photograph of cars and motor vehicles", "cars driving on the road"],
    "Trains": ["a train on railway tracks", "a passenger train at a railway station"],
    "Aircraft": ["an aeroplane in flight or at an airport", "a passenger aircraft"],
    "Office": [
        "a desk with computer in an office",
        "an office workspace with monitor and keyboard",
    ],
    "Interiors": ["an indoor room in a home", "a photograph of a furnished living room"],
    "Documents": ["a document page full of text", "a scan or photograph of a printed letter"],
    "Screenshots": ["a screenshot of a computer interface", "a screenshot from a phone"],
    "_overcast": [
        "an outdoor scene in cloudy overcast dull weather",
        "a pale grey sky with no direct sunlight",
    ],
    "_dark": ["a dark scene at night", "an indoor scene lit by artificial light"],
    "_plain": ["a blank square of a solid colour", "a plain empty background or abstract pattern"],
    "_activity": ["a person doing everyday things at home", "an ordinary everyday scene at home"],
    "_indoor_sport": [
        "a game of rugby or American football",
        "a baseball game",
        "an indoor sports arena",
    ],
}


def file_hash(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(checkpoint, tokenizer_path, target):
    if file_hash(checkpoint) != "10921310ddef06557ec1598d1260470a0a4db53f70ffe0deb60b946dcad6d27a":
        raise ValueError("Unexpected upstream checkpoint")
    if (
        file_hash(tokenizer_path)
        != "6d9109cc838977f3ca94a379eec36aecc7c807e1785cd729660ca2fc0171fb35"
    ):
        raise ValueError("Unexpected upstream tokenizer")
    target.mkdir(parents=True, exist_ok=True)
    onnx.utils.extract_model(
        str(checkpoint),
        str(target / "tinyclip-vision-u8.onnx"),
        ["pixel_values"],
        ["image_embeds"],
        infer_shapes=False,
    )
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    model = ort.InferenceSession(str(checkpoint), opts, providers=["CPUExecutionProvider"])
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    vectors = []
    # Run one text at a time so dynamic quantisation scales stay independent
    # of the size and composition of the vocabulary.
    for name, descriptions in PROMPTS.items():
        variants = []
        for prompt in descriptions:
            ids = np.array([tokenizer.encode("a photo of " + prompt).ids], dtype=np.int64)
            out = model.run(
                ["text_embeds"],
                {
                    "input_ids": ids,
                    "attention_mask": np.ones_like(ids),
                    "pixel_values": np.zeros((1, 3, 224, 224), dtype=np.float32),
                },
            )[0][0]
            variants.append(out / np.linalg.norm(out))
        average = np.mean(variants, axis=0)
        vectors.append(average / np.linalg.norm(average))
    np.save(target / "tinyclip-prompts.npy", np.asarray(vectors, dtype="<f4"), allow_pickle=False)
    (target / "tinyclip-labels.json").write_text(
        json.dumps(list(PROMPTS), indent=2) + "\n", encoding="utf-8", newline="\r\n"
    )


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
