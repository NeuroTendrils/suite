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

Choose **Decoder: Ready now** in BCI Lab > Live. The model file is `live/models/population_motor3.npz` (220 kB);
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

## Dec 30 retrain: a 2 s decision window

The first model decided on a 3 s window starting 0.5 s after the cue. Motor-imagery desynchronisation is strongest
in the first two seconds, so a shorter, earlier window both answers a second sooner and drops EEG that carries
little. The retrained model decides on the newest 2 s (0.25 to 2.25 s after the cue in training). Its band filters
also run over 1 s of earlier EEG, which is then dropped: the live buffer always has that second, and filtering a
window on its own distorts its edges.

Same 109 people, same leave-one-person-out test (last imagery run, 10 unlabelled windows for alignment, no
labelled trials):

| Model | Mean accuracy | Median | People above 60% |
|---|---|---|---|
| Dec 26, 3 s window | 62.1% | 60.0% | 49 / 109 |
| Dec 30, 2 s window, 1 s filter lead-in | 65.1% | 66.7% | 60 / 109 |

Better for 50 people, worse for 29, the same for 30 (paired Wilcoxon p = 0.009). Without the 1 s lead-in the
2 s window scored 64.2% (43 better, 31 worse, p = 0.06), so most of the gain needs it. Several windows were tried
on the same people before this one was chosen; choosing on half the people and testing on the other half picked the
same window, and it still gained there (63.1% to 64.4%). Per person:
`docs/results/neurotendrils_decision_window_per_person.csv`, checked by `backend/tests/test_headline_numbers.py`.
Rebuild with `python -m suite_backend.sim.train_population --data <EEGMMIDB folder>` (defaults `--win-s 2
--lead-s 0.25 --pad-s 1`). The model file now records its window, and the live decoder reads it from there.

Also tried, no clear gain: five narrower bands instead of mu and beta (62.3%), a stronger penalty on the logistic
regression (62.1%).

**Research caps: a 7-channel model (Dec 31).** Seven motor channels (C5, C3, C1, Cz, C2, C4, C6), same 2 s window
and lead-in, same leave-one-person-out test on the same 109 people: **67.3%** mean (median 66.7%), against 65.1% for
C3/Cz/C4. Better for 44 people, worse for 25, the same for 40 (paired Wilcoxon p = 0.019); 60 of 109 above 60% in
both. The live session picks it by itself when the device has all seven channels
(`live/models/population_motor7.npz`, `transfer.model_for`); everything else keeps the 3-channel model. Rebuild
with `python -m suite_backend.sim.train_population --data <folder> --channels C5,C3,C1,Cz,C2,C4,C6`. Per person:
column `acc_7ch_2s_window_dec31_model` of the CSV above.

**The EMOTIV Insight montage does not suit hand imagery.** Its five sensors (AF3, AF4, T7, T8, Pz) taken from the
same EEGMMIDB recordings gave 56.8% with the same method, against 62.1% for C3/Cz/C4. None of them sits over the
hand area. On an Insight, the ready-now hand decoder should not be expected to work; the clench switch and
mental-state signals are the better match.

## Lower latency in the live buffer

`LiveSession` used to shift its whole 30 s buffer on every pull (`np.roll`). It is now a ring buffer. On a 64-channel,
500 Hz stream with 50-sample chunks, pull + read of a 2 s window went from 0.607 ms to 0.014 ms (median, 2,000
calls). On the 3-channel headsets this was never the bottleneck; on research caps it was most of the decode time.
