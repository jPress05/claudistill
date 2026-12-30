# Claudistill

A native macOS SwiftUI app to extract, browse, search, preview, and export local Claude Code Desktop, Claude CLI, and Claude Cowork conversation transcripts. Runs 100% locally with zero external Python packages.

## Features

- **3-pane native macOS UI:** Browse by library category, project, or date with keyboard navigation and multi-select batch export.
- **Side session awareness:** Groups `btw` and side-task sessions under their parent conversations with jump-to-parent and combined export support.
- **Flexible exports:** Export clean transcripts as **Markdown**, **HTML**, or **JSON**, with optional tool call and system event details.
- **Companion structure maps:** Optionally emit compact **Markdown** (`.map.md`) or **JSON** (`.map.json`) turn/line indexes beside each transcript or inside a `Maps/` subfolder.
- **Project subfolder organization:** Optionally sort both single and batch exports into per-project subfolders in your default export directory.
- **Fast search:** Filter by title/project instantly, or toggle full-text search across transcript JSONL files.

## Requirements

- **macOS 14.0+ (Sonoma)**
- **Python 3** (pre-installed via Xcode Command Line Tools or Homebrew)
- Local session logs from Claude Code Desktop, Claude CLI, or Claude Cowork

## Install via Homebrew

```bash
brew tap jPress05/tap
brew install --cask claudistill
```

Or install in one command:

```bash
brew install --cask jPress05/tap/claudistill
```

> **First launch (Gatekeeper):** Releases are ad-hoc signed rather than Apple-notarized. If macOS blocks the app on first launch, run:
> ```bash
> xattr -dr com.apple.quarantine "/Applications/Claudistill.app"
> ```

## Build from Source

```bash
git clone https://github.com/jPress05/claudistill.git
cd claudistill
./scripts/build_app.sh --install
```

To produce a universal (`arm64` + `x86_64`) release archive:

```bash
./scripts/build_app.sh --universal --zip
```

## Privacy

All discovery, search, preview, and export operations read local files on your Mac (`~/Library/Application Support/Claude/` and `~/.claude/projects/`) and never send data over the network.

## Acknowledgments

Inspired by [ZeroSumQuant/claude-conversation-extractor](https://github.com/ZeroSumQuant/claude-conversation-extractor) (MIT License) by Dustin Kirby, a CLI utility for exporting local Claude Code conversation logs.

## License

MIT — see [LICENSE](LICENSE). This is an independent project and is not affiliated with Anthropic.
