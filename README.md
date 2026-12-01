# Nudge

English · [한국어](README.ko.md)

Ask Claude Code or Codex to investigate what you make, from model evaluations and software changes to exported video and music. Nudge turns the findings, evidence and next steps into one HTML file you can open offline or share with a colleague.

See a real external PR before installing. In Google’s Go client, two empty lists vanished from the HTTP request on the baseline. The same checks passed at the proposed revision. [Read the measured finding](https://aidendef.github.io/nudge/go-github.html#finding-1) · [Upstream PR](https://github.com/google/go-github/pull/4736)

Two reviews use the same filename. What will the second save do after this change?

```diff
- tmp.persist_noclobber(path)?;
+ tmp.persist(path)?;
```

Take 30 seconds: predict the result, reveal it, then look away and explain which change you would reject and why.

<details>
<summary>Reveal the measured result</summary>

The candidate exits successfully and replaces the first report. We rejected it because the original bytes must survive. The baseline refuses the second save and preserves them.

</details>

[**Open a real report**](https://aidendef.github.io/nudge/) · [Reproduce the experiment](docs/cases/report-overwrite/README.md)

**Noncommercial use.** Anyone may use and adapt Nudge for noncommercial purposes. Commercial use, including internal work primarily for commercial advantage, requires separate permission from the rights holder. When sharing copies or adaptations, credit the project and identify changes. Third-party components retain their own licenses. [CC BY-NC 4.0](LICENSE)

## Try it in your project

On macOS or Linux, install Git and Rust with Cargo, then run:

```sh
git clone https://github.com/aidendef/nudge.git
cd nudge
./scripts/install-skill.sh claude   # For Codex, run ./scripts/install-skill.sh codex
```

Open a new agent session in your own project. Select `/nudge` in Claude Code or `$nudge` in Codex and give it a question:

> Review only src/search and its tests. What evidence explains slow searches? If we need more data, tell me what to measure. Save the report as search-review.html.

You can also ask the agent to interview you about a recent incident. Open the HTML path returned by the agent. Each finding includes its evidence, verification status and next step. Review the paths and measurements before sharing the file. Use a new filename for each investigation.

The personal workflow runs with your existing agent and the local `nudge-report` binary. If the agent cannot find the binary, add Cargo's install directory (usually `~/.cargo/bin`) to PATH and reopen the agent.

## Use it on what you make

Select Nudge in Claude Code or Codex, point it at a local artifact, and ask a question with a decision attached. A GitHub repository is optional.

| Product | Example request |
|---|---|
| Model | Compare the two evaluation CSVs on matching cases. Count missing cases separately. |
| Backend | Send the same empty list before and after this change and compare the request bodies. |
| Frontend | Can I start the player using only the keyboard? Record which steps you tried in a browser. |
| AI video | Does this exported MP4 meet the 1080×1920, 30 fps delivery specification? |
| AI music | Compare duration, channels and sample rate for these masters. Flag the vocal passage for a listener to judge. |

Media inspection depends on tools available to the host agent, such as FFmpeg’s ffprobe. Record reviewer feedback for questions of taste. Teams can separately evaluate a change to their investigation instructions in the shared workspace.

## Review a public GitHub repository or pull request

For a whole repository, ask: “Use Nudge to review https://github.com/github/gitignore. Check whether the Python template ignores virtual environments and save the evidence as HTML.” This checks out the default branch at a pinned commit in a new local folder. For a proposed change, pass a PR URL as below.

With Python 3, Git and the skill installed, open Claude Code or Codex in the directory where you want to keep the review and ask:

> Use Nudge to review https://github.com/google/go-github/pull/4736. Check how the request body changes and save the findings to google-pr.html.

Replace the URL with a public PR from your chosen organization. The skill fetches the PR head and its merge base and records both revisions with the local diff. Anonymous GitHub API rate limits apply.

To prepare the snapshot yourself, run `python3 ~/.claude/skills/nudge/scripts/public_github.py https://github.com/google/go-github/pull/4736` in the desired directory. For Codex use `~/.agents/skills/nudge/scripts/public_github.py`. Open the printed folder to inspect the PR metadata and diff or ask the skill to review it.

## Shared team workspace

For shared investigations, an administrator runs the workspace server, registers the team's permitted assets and grants scoped access. Connect the agent through the Rust MCP connector. Approving and replaying an automated experiment also requires a trusted observer installed on the server for that asset. [Workspace setup and access guide (Korean)](docs/pilot.md)

Teams can test a proposed change to their investigation instructions on held-out cases, download the comparison as an offline HTML report, and approve or roll back the version used by future investigations. [Team strategy pilot (Korean)](docs/pilot.md#팀-기준-조사-지침-고정)

## Repository layout

| Path | Contents |
|---|---|
| `src/bin/` | Offline HTML report CLI and MCP connector |
| `src/main.rs` | Registered Git asset inventory |
| `.agents/skills/nudge/` | Agent investigation instructions |
| `nudge/` | Shared workspace API, web UI and access control |
| `deploy/`, `scripts/` | Workspace deployment and local installation |
| `docs/cases/`, `tests/` | Reproducible public experiments and product tests |
