# How it works, and what it cannot do

## Each minute

1. If you are on a call or paused, the camera stays closed.
2. Otherwise the camera opens for 30 seconds. Closing it in between saves battery and leaves it free for other apps. It stays open while the dashboard is open, or all day if you choose that.
3. The models find the nearest face, the shoulders and nearby objects. Other people in view are ignored.
4. The numbers for that minute are saved, and the frames are dropped.
5. The rules decide whether one reminder is worth showing.

## AI models

| Job | Model | Trained by its makers on | Licence |
|---|---|---|---|
| Face and iris, 478 points | MediaPipe Face Mesh | Google's own data | Apache 2.0 |
| Shoulders and head | MediaPipe Pose (BlazePose) | Google's own data | Apache 2.0 |
| Cup, bottle, phone, food | YOLOX-Tiny | COCO 2017, 80 object types | Apache 2.0 |
| Coughs and sneezes | YAMNet | Google AudioSet | Apache 2.0 |
| Wake word and commands | Vosk, small Indian English model | See the maker's site | Apache 2.0 |
| Naming food, conversation | Gemini, optional, runs at Google | Google | Google's terms |
| Eye signs | EfficientNet-Lite0, trained for this project | See training/README.md | Research use only |
| Skin signs | EfficientNet-Lite0, trained for this project | See training/README.md | Research use only |
| What is normal for you | Median and MAD baseline, learned from up to 28 of your own days | Your readings, on your computer | Part of this project |

All of these run on an ordinary processor.

## Eating, drinking and sound

- **Eating** is three moves of a hand to the mouth within 90 seconds, with food or cutlery seen in the last minute. Without food in view it is only a "maybe", and counts only if Gemini confirms it. One meal is one entry for 40 minutes.
- **Meal reminders** come 20 minutes after your usual time if no meal was seen or logged, and repeat every 45 minutes for about two hours.
- **Sound** was tested on 248 clips from [ESC-50](https://github.com/karolpiczak/ESC-50), streamed through the app. Of 40 cough clips 34 were caught, and of 40 sneeze clips 27. 9 sneeze clips counted as coughs. False counts: 4 of 12 breathing clips and 3 of 12 laughing clips as coughs, 4 of 12 laughing clips as sneezes. The alarm level was chosen on the same clips, so expect somewhat worse in real use. It cannot tell who coughed.
- **Guardian** handles everyday commands with fixed rules on this computer. Words about symptoms or medicine get a fixed answer and never go to Gemini, whose terms do not allow medical advice. A word list can miss some.

## The screening agent

1. **Guide.** It asks for one change at a time (closer, more light, hold still) until the picture is good. Poor frames are never judged.
2. **Look.** Two trained models check each eye, the forehead and both cheeks on at least 15 good frames.
3. **Decide.** A sign counts only if its average score passes the alarm level and most frames agree. If a region clearly does not look healthy but no sign stands out, it says it is not sure.
4. **Ask.** Fixed questions for each sign decide how soon to act. An answer can raise the urgency and never lower it.
5. **Advise.** It suggests a check-up, adds it to the plan, and shows how often it was right in testing.

The models are EfficientNet-Lite0 networks that started from ImageNet weights and were trained on public photos. The questions and advice are fixed text, not generated, so they can be reviewed.

### How it was tested

| | Eye | Skin |
|---|---|---|
| Different photos used for training | 1,561 | 2,459 |
| Different photos kept aside for testing | 423 | 663 |
| Balanced accuracy, webcam-like pictures | about 90% | 83% |
| Healthy photos wrongly flagged | 4.8% | 2.0% |

- The raw sets held many turned and recoloured copies. Copies were joined and kept on one side of the split, because otherwise the scores would be far too high. A few copies may have slipped through.
- Alarm levels were set on healthy faces that were not used for the false alarm figures.
- "Crusted sores" had only 6 test photos, so that sign is switched off.
- The uneven-face limit is 0.12. About 1 to 2 of 100 ordinary faces were above it. It was not tested on people with facial weakness.

### Known weak points

- Nearly all test photos were close-ups. Only 9 photos showed a whole face with a skin sign, and there were none with an eye sign in the final test, so real accuracy at a desk is not known.
- Labels came from the internet, not from an examination, and some are wrong.
- Accuracy was not measured by skin tone, age or sex, because the sets do not say. Redness is harder to see on darker skin, so expect more misses there.
- Lipstick, make-up, shaving, glasses and coloured light can mislead it.

### What it does not claim

It does not predict diabetes, anaemia, heart, liver or thyroid disease from a face. No open data was found that could support this with an ordinary webcam. The self-check covers those with questions. A product that screens for disease is a medical device in most countries, and needs ethics approval, a clinical study and approval before public use.

## Guidelines used

| Topic | Rule in the app | Source |
|---|---|---|
| Exercise | 150 to 300 minutes of moderate activity a week, plus strength work on 2 days | [WHO, 2020](https://www.who.int/news-room/fact-sheets/detail/physical-activity) |
| Fruit and vegetables | At least 400 g a day, about 5 portions | [WHO](https://www.who.int/news-room/fact-sheets/detail/healthy-diet) |
| Sugar and salt | Free sugars under 10% of energy, salt under 5 g a day | [WHO](https://www.who.int/news-room/fact-sheets/detail/healthy-diet) |
| Drinks | 1.6 L a day for women, 2.0 L for men | [EFSA values](https://pmc.ncbi.nlm.nih.gov/articles/PMC4713949/) |
| Eye breaks | 20 seconds, every 20 minutes, 20 feet away | [AAO](https://www.aao.org/newsroom/news-releases/detail/protect-your-eyes-from-too-much-screen-time) |
| Waist and BMI | Waist under half your height, and lower BMI ranges for some family backgrounds | [NICE NG246](https://www.nice.org.uk/guidance/ng246) |
| Blood sugar test | Age 35 to 70 with BMI above the healthy range | [USPSTF, 2021](https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/screening-for-prediabetes-and-type-2-diabetes) |
| Blood pressure | Yearly from 40 or at higher risk, otherwise every 3 to 5 years | [USPSTF](https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/hypertension-in-adults-screening) |

These are defaults of this app, not official limits: standing up every 50 minutes, 8 hours of screen time, 8 blinks a minute, 45 cm distance, 15 minutes of phone use in 30, and the sleepiness and slouching thresholds. WHO advises less sitting but gives no exact limit. The self-check advice follows common clinical practice. Have a health professional review it before you offer this app to the public.

## What has not been checked

- Habit tracking has not been measured against clinical equipment or across a range of people.
- Drink and meal detection were not tested with recordings of real people eating or drinking.
- The voice was tested with computer voices only, not with people, accents or noise.
- Children, pregnancy-specific advice and medical conditions are outside its scope.

## Ideas for the next version

- A small study with an eye or skin clinic: the best way to learn the real accuracy.
- A tongue model, from photos taken in one way and labelled by a clinician.
- A phone app that shares real phone screen time, steps and sleep.
- A better food recogniser, trained on [Food-101](https://data.vision.ee.ethz.ch/cvl/datasets_extra/food-101/) plus photos of local dishes. Check each dataset's licence first.
- More languages for the dashboard and voice.
