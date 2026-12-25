# Paper Review Desk

[中文](README.md)

**You act as the supervisor, AI does the revising, and nobody copies text back and forth.** [Introduction and demo (Chinese)](https://sylvaning.github.io/paper-review-desk/) · [Demo video (Chinese captions)](https://sylvaning.github.io/paper-review-desk/#video)

Revising in a chat window makes you the go-between: paste a passage, explain where it belongs, copy the answer back, fix the format, and
repeat. Here you comment on the manuscript itself. The AI edits it in place and saves a new version, and you check every change. You can also link the project that holds your
code and results and have the AI draft sections from it. Works with Word and Markdown and runs on your own machine. The interface is currently in Chinese only.

![Tracked changes and per-comment results after an AI revision](docs/result.png)

1. **Comment** on text, figures or tables in the browser.
2. **Hand over to AI**: pick the comments and the tool. The result is saved as a new version; old versions never change.
3. **Check**: the page switches to tracked changes. Every comment gets a result and a reason. Requests that lack evidence or
   contradict the manuscript's own data are flagged or declined instead of being made up.

- Needs only the Python 3.10+ standard library. No Word installation is required.
- Manuscripts, comments and versions are plain local files. Text is sent to the AI service you choose only when you ask for a revision.

## Quick start

1. Install [Python](https://www.python.org/downloads/) 3.10 or later. On Windows, tick "Add python.exe to PATH".
2. Choose Code → Download ZIP on this page and unzip it anywhere.
3. Double-click `start-windows.bat` (Windows) or `start-mac.command` (macOS), or run `./start.sh` (Linux).
   If macOS refuses to open it, allow it under System Settings → Privacy & Security.

The browser opens by itself. Drop your paper onto the page, or try the example first. Keep the launcher window open while you work.
From a terminal, run `python3 -m paper_review_desk`, or `pip install .` and then `paper-review-desk`.

Your original files are never touched: imports are copies. They are stored in a folder named `论文审稿台` in your home folder, with one
subfolder per paper, and every save is a new `.docx` file. You can change the location at the bottom of the paper list. The program
folder holds no papers, so you can update by replacing it.

## Features

- Import `.docx` and `.md` files as a new paper, a new version or supplements, including existing Word comments.
- Choose a folder: the main text, supplements and their versions are matched automatically, and files already imported are skipped.
- Write a new paper in Markdown with live preview, autosaved drafts, formulas, tables and images. Every saved version also
  produces a Word file.
- A working folder on the machine running the server: new papers and exports are saved there, and each save shows a notice
  with the file's location.
- A small panel in the lower left shows word counts for the paper, the current section and the selection, and the last update.
  It can be hidden.
- Any number of supplementary files, with hover previews for references such as "Fig. S1".
- Comments on text, paragraphs, sections, figures, figure regions, tables or the whole paper, each of which can be resolved,
  declined or reopened.
- Edit it yourself, without AI: click any text, heading or table cell to change it, add or delete paragraphs, then save all
  changes as one new version. Open comments follow to the new version. Formulas and images still need Word, except in
  Markdown papers, where the source is edited directly.
- Comparison of any two versions, covering text, figures and tables. Each figure and table has its own version history,
  where it can also be commented on.
- Export to Word with native comments, an offline page, a combined comment list, or a full backup.
- Pre-submission checks for numbering, citations, abbreviations and leftover placeholders.
- Seven themes, or follow the system setting.

## Revising with AI

Either add an API key (DeepSeek, Qwen, Kimi, GLM, or any OpenAI-compatible service, including a local Ollama) in the revision dialog,
or install and sign in to [Claude Code](https://code.claude.com/docs) or [Codex](https://github.com/openai/codex) on the machine
running the server. Keys are stored only in the library's `services.json`. The AI never touches your files. It receives the text and
comments and returns a list of replacements, which are checked against the original before a new version is written. Replacements
that do not match are dropped and reported. Always review the result.

If the paper is based on a project, run the server where the project lives and link its folder. The AI can then list, search and read
files there before revising, and cites the files it relied on. Access is read-only and limited to that folder. Whatever it reads is
sent to the AI service you chose, so exclude confidential folders and list names that must be masked. Hidden and key files are
never provided. Text and Word files are supported; Excel, PDF and images are not.

To draft a paper from a project, create one from a template, comment on each section with what it should contain, link the project and
start the revision. The AI writes from what it finds and lists what is missing. It does not search the literature or insert figures.
Drafting needs a Markdown paper, because the AI cannot add paragraphs to Word files.

To use another tool, set `PAPER_REVIEW_DESK_AI` to a command that reads the prompt from standard input and writes JSON to standard
output. Alternatively, copy the prompt, or open the paper's folder in any AI tool that can edit files and ask it to follow
`待处理批注.md`.

## Security

The server listens on `127.0.0.1` only, and you do not need to log in. On a shared Linux machine it checks which system account a
connection belongs to: yours, including connections forwarded through SSH or VS Code, is let in directly, and any other account
must enter the token stored in the library's `token` file. Accounts are not distinguished on Windows and macOS, so use
`serve --token` if you share the computer. It is a single-user tool without accounts or HTTPS,
so do not expose it to the internet. For a remote server, use `ssh -L 18765:127.0.0.1:18765 host`.

## Known limitations

- Formulas, images and cross-references in Word papers must be edited in Word.
- Pages show the content structure, not Word's pagination or exact layout.
- The launchers for Windows and macOS have not been tested on real machines yet. Please open an issue if one fails.

## Tests

```bash
python3 -m unittest
```

## License

MIT. The review interface builds on
[scientific-project-viewer](https://github.com/deathcats4/scientific-project-viewer). See [NOTICE.md](NOTICE.md) for all
third-party components.
