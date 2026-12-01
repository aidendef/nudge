# Nudge

English · [한국어](README.ko.md)

Use Claude Code or Codex to decide what to improve in anything you make or do. Nudge turns the findings, evidence and next steps into one HTML file you can open offline or share with a colleague.

> “Here is what I tried and what happened. Help me choose the next change and how to tell whether it worked.”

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

> Look at my draft and the feedback from the last attempt. Which change should I try first, and how will I know it helped? Save the report as review.html.

You can also ask the agent to interview you about a recent incident. Open the HTML path returned by the agent. Each finding includes its evidence, verification status and next step. Review the paths and measurements before sharing the file. Use a new filename for each investigation.

The personal workflow runs with your existing agent and the local `nudge-report` binary. If the agent cannot find the binary, add Cargo's install directory (usually `~/.cargo/bin`) to PATH and reopen the agent.

## Start with any kind of work

Tell Nudge what decision you face and what you can share. One artifact is enough to inspect its current state. Two versions can be compared under the same conditions. If the work is still an idea or happened away from a computer, start with an interview.

> I’m unsure what to improve in my last attempt. Ask me what I wanted and what actually happened. Help me choose one thing to check, and record how I’ll judge the next attempt.

The report carries the decision criterion, observations, evidence and next action. Where direct inspection is unavailable, it can record a question for the person who can judge the result.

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
