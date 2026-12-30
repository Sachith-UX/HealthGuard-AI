# Train the screening models

The app ships with two trained models, so you only need this to improve them or to add a new one, such as tongue.

## 1. Set up

From the project folder, with Python 3.12:

```
python -m venv .venv-train
.venv-train/bin/pip install -r requirements.txt -r training/requirements.txt     # Windows: .venv-train\Scripts\pip
```

A normal laptop needs about 30 minutes per model. A graphics card is not used.

## 2. Get the photos

| Model | Photos used for the shipped version | Files | Different photos after cleaning |
|---|---|---|---|
| Eye | https://github.com/Tejender09/Eye-Disease-Detection, folder `datasets/raw` | 14,311 used | about 2,300 |
| Skin | https://github.com/MuhammadNehalAhmad324/Skin-Disease-Detection | 7,143 used | about 3,700 |

**Rights:** neither repository states a licence, and many photos carry watermarks from DermNet or stock photo sites. Use them for learning and research only. Before you sell or publish a product, train again on photos you have the right to use, for example:

- [PAD-UFES-20](https://data.mendeley.com/datasets/zr7vgbcyr2/1), 2,298 phone photos of skin lesions, most cancers proven by biopsy
- [Eyes-defy-anemia](https://ieee-dataport.org/documents/eyes-defy-anemia), 218 eye photos for paleness
- [BioHit tongue images](https://github.com/BioHit/TongeImageDataset), 300 tongue photos, without disease labels
- Your own photos, collected with consent and labelled by a clinician. This is the best option.

## 3. Prepare and train

```
python training/prepare.py eye  --data path/to/Eye-Disease-Detection/datasets/raw
python training/train.py   eye  --faces path/to/Skin-Disease-Detection/normal path/to/Skin-Disease-Detection/wrinkle

python training/prepare.py skin --data path/to/Skin-Disease-Detection
python training/train.py   skin --faces path/to/Skin-Disease-Detection/wrinkle
```

`train.py` prints the test results and writes `models/screening/<name>.onnx` and `.json`. Restart the app to use them.

## Why the preparation step matters

Of the 14,311 eye files, most are turned, mirrored or recoloured copies. If copies of one photo are in both training and testing, the model is tested on pictures it has memorised and the score looks far too good. `prepare.py` finds copies by name and by matching fine details, and keeps every copy on one side.

## Add a model, such as tongue

1. Make one folder of photos per sign, plus one of healthy tongues. Take all of them the same way, or the model will learn the camera and not the sign.
2. Add a `"tongue"` entry to `TASKS` in `prepare.py`, with the healthy class first.
3. Add each sign to `SIGNS` in `healthguard/screening.py`, with advice checked by a clinician.
4. Run the two steps above with `tongue`.

The app then asks the person to put their tongue out at the end of each screening. A sign needs at least 20 different test photos, otherwise it stays switched off.
