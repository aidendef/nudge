# Nudge

English · [한국어](README.ko.md)

Ask Claude Code or Codex to investigate files you choose. Nudge turns the findings, evidence and next steps into one HTML file you can open offline or share with a colleague.

[**Open a real report**](https://aidendef.github.io/nudge/) · [Reproduce the experiment](docs/cases/report-overwrite/README.md)

**Can a second investigation overwrite the first report?** We changed one line in Nudge, ran both binaries and compared the saved files. The candidate silently replaced the first review. The report shows the evidence behind the decision to reject that change.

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

## Shared team workspace

For shared investigations, an administrator runs the workspace server, registers the team's permitted assets and grants scoped access. Connect the agent through the Rust MCP connector. Approving and replaying an automated experiment also requires a trusted observer installed on the server for that asset. [Workspace setup and access guide (Korean)](docs/pilot.md)

## Repository layout

| Path | Contents |
|---|---|
| `src/bin/` | Offline HTML report CLI and MCP connector |
| `src/main.rs` | Registered Git asset inventory |
| `.agents/skills/nudge/` | Agent investigation instructions |
| `nudge/` | Shared workspace API, web UI and access control |
| `deploy/`, `scripts/` | Workspace deployment and local installation |
| `docs/cases/`, `tests/` | Reproducible public experiments and product tests |
