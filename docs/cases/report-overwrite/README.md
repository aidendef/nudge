# Can a second review overwrite the first?

[Open the measured report](https://aidendef.github.io/nudge/). This is a regression experiment on Nudge's own CLI. The one-line candidate was introduced for this experiment.

From a full clone of Nudge, with Git, Cargo and Python 3 installed, run this command. Choose a new filename each time.

```sh
python3 docs/cases/report-overwrite/reproduce.py review.html
```

The script checks out the [baseline source](https://github.com/aidendef/nudge/blob/dc5b79ddf5d8b71325dd24c65ab54959fcb4fc59/src/bin/nudge-report.rs) in a temporary directory and builds it. It changes `persist_noclobber(path)` to `persist(path)` and builds the candidate. Each binary receives two different review titles and the same output filename. The check compares the bytes saved after each run and the second exit code. Dependencies are downloaded on the first build.

| Second save | Exit code | First report preserved |
|---|---:|---|
| Baseline | 1 | Yes |
| Candidate | 0 | No |

The script writes the decision to HTML only when it observes both expected outcomes.

Next to the measured evidence, **Reproduce this result** opens the instructions at the revision used for the experiment. To run that historical recipe without changing your current checkout:

```sh
git worktree add --detach ../nudge-report-replay 8a1d6e95c1f30ca4a28846da3ecb5d77f2893ad7
cd ../nudge-report-replay
python3 docs/cases/report-overwrite/reproduce.py review.html
```

The current public example also includes **Copy Markdown**. It copies the decision, the two measured outcomes and the pinned reproduction link. If the browser restricts clipboard access, select the Markdown and copy it manually. Ordinary local reports keep the verification text supplied for each finding.
