# Ready-now decoding (no calibration)

Every motor-imagery BCI makes a new user sit through cued calibration before the arm moves: "imagine your left
hand... now your right", for minutes. With the 3-channel headsets students can afford, the decoder that comes out of
it is often barely above chance. The Suite can now skip that step.

**How it works.** `live/transfer.py` ships a model trained in advance on 105 people from PhysioNet EEGMMIDB (C3, Cz,
C4, imagined left vs right hand, mu and beta bands, Riemannian tangent-space features, logistic regression). The
biggest difference between people is the overall shape of their EEG covariance, so each person's data is first
re-centred on their own mean covariance (Riemannian alignment: [Zanini et al. 2018](https://doi.org/10.1109/tbme.2017.2742541); [He & Wu 2020](https://doi.org/10.1109/tbme.2019.2913914)). That mean needs no
labels. The Suite collects it from ten 3-second windows of whatever the person is doing, about 30 s, and then
starts decoding. If the person does give labelled trials, "Fine-tune" adds them to the population data at 10x
weight.

Choose **Decoder: Ready now** in BCI Lab > Live. The model file is `live/models/population_motor3.npz` (216 kB);
rebuild it with `python -m suite_backend.sim.train_population --data <EEGMMIDB folder>`.

## Results (offline, leave one person out, 105 people)

Each person's last imagery run is the test. "Own decoder" is trained only on that person's labelled trials from
their first two runs. "Population" is trained on the other 104 people, aligned on this person's unlabelled
calibration-run EEG, plus the labelled trials shown. Random draws of trials, 10 repeats.

| Labelled trials from the person | Own decoder | Population + alignment | Better for |
|---|---|---|---|
| 0 | cannot train | 62.6% | |
| 4 | 53.7% | 62.5% | 78/105 people (p = 6e-9) |
| 8 | 55.8% | 62.6% | 76/105 (p = 4e-7) |
| 16 | 57.3% | 62.7% | 69/105 (p = 3e-5) |
| all (about 30, roughly 4 minutes of cues) | 58.6% | 63.3% | 52/105 (p = 0.006) |

With **no labelled trials at all**, the population model (62.6%) beats each person's own decoder trained on every
calibration trial (58.6%; p = 0.018). Aligning on only the first 10 unlabelled windows, which is what the app does,
gives 61.4% offline and 62.0% in `train_population`'s own check, still no worse than full calibration (p = 0.16).
Without alignment the pooled model gets 59.5%, so alignment is what makes pooling work. Per-person numbers:
`docs/results/neurotendrils_calibration_transfer_per_person.csv`, checked by `backend/tests/test_headline_numbers.py`.

Limits: this is replayed public EEG, not a live user; EEGMMIDB is one lab's 64-channel gel cap reduced to three
channels, and a consumer headset will differ; 62% is still far from reliable control, which is why the clench
switch, the safety gate and shared autonomy stay in the loop.

## Lower latency in the live buffer

`LiveSession` used to shift its whole 30 s buffer on every pull (`np.roll`). It is now a ring buffer. On a 64-channel,
500 Hz stream with 50-sample chunks, pull + read of a 2 s window went from 0.607 ms to 0.014 ms (median, 2,000
calls). On the 3-channel headsets this was never the bottleneck; on research caps it was most of the decode time.
