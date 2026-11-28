<p align="center">
  <img src="gui/assets/automato.png" alt="Automato logo" width="128">
</p>

<h1 align="center">Automato</h1>

<p align="center"><b>English</b> · <a href="README.es.md">Español</a></p>

<p align="center">
  <strong>AI-assisted email for Windows where the AI only proposes and you decide.</strong><br>
  Every proposal goes through a security boundary, waits for your explicit approval, and
  is carried out by an isolated connector.
</p>

<p align="center">
  Windows 11 · Python 3.14 · Standard library only + PySide6 · Apache 2.0 License
</p>

---

> **Status:** under active development; Phase 6 (batch sending) is finished.
> It works and has 631 automated tests, but it **has not undergone an external audit** and
> has only been tested on one machine. Read [Current limitations](#current-limitations)
> before using it with your real account.

## Table of contents
- [What it does](#what-it-does)
- [Why it's different](#why-its-different)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Installation](#installation)
- [Getting started](#getting-started)
- [Send modes](#️-send-modes)
- [Batch sending](#batch-sending)
- [Current limitations](#current-limitations)
- [Tests](#tests)
- [Documentation](#documentation)
- [No warranty, use at your own risk](#️-no-warranty-use-at-your-own-risk)
- [Authorship and license](#authorship-and-license)

## What it does
- **Ask the AI for an email.** You describe what you need and who it is for. The AI writes a draft in the language of your request, and you review it before anything happens.
- **Write the email yourself**, without AI, with an **address book** taken from your tables. It goes through the same checks and the same approval.
- **Deliver it the way you prefer:**
  - as a draft in Gmail (through the Google API);
  - opened in Gmail web, Outlook web, or your email program, so you press Send yourself.
- **Batch sending from an Excel or CSV file:**
  - with a `{Name}`, `{Company}`... template, or with a tailored email written by the AI for each row;
  - each one at its scheduled time, with a review of every email and a single signed approval.
- **Any compatible AI provider** (NVIDIA NIM, Anthropic, OpenAI and others), with the model and limits you choose.
- **Attachments** checked by their content, **your details** (`[YOUR NAME]`, `[COMPANY]`) filled in automatically if you want, and **send modes** with an undo window, limits and pause.

## Why it's different
Most AI email tools hand the AI the keys to your account. Automato does the opposite:

- **The AI cannot do anything on its own.** It runs in a **Windows AppContainer with no capabilities**: no network, no files, no Credential Manager, and no ability to create processes. It can only return text.
- **The AI does not choose the recipient.** The address must have been typed by the user in the request, and in batches it is set by the table. The AI does not see the batch addresses.
- **What you approve is exactly what goes out.** The Supervisor signs the approval over the hash of the content, with a key that exists only in memory, and the connector re-checks everything before acting.
- **The files you upload are hostile data.** CSV and XLSX files are read in a separate isolated process, with limits, and their XML is read without DTDs or entities.
- **Everything is logged without content.** HMAC audit chains detect tampering and store only hashes and sizes, never texts or addresses.
- **No third-party dependencies** except PySide6 for the interface, which is installed by verifying its hashes and is checked on every startup.

## How it works
```
Supervisor (window · signs approvals · Windows Job that closes everything on exit)
 └─ Security Bridge — the boundary: closed schemas, filters and rules
     ├─ AI Worker    — AppContainer with NO capabilities (no network, no files, no secrets)
     ├─ AI Gateway   — network ONLY to your AI provider; holds your key; limits
     └─ Connector    — network ONLY to Google; re-validates every order before acting
 └─ Table reader — AppContainer with no capabilities; reads your CSV and XLSX files and nothing else
```
The processes talk to each other over anonymous pipes with strict, numbered JSON messages. The details are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## Requirements
- **Windows 11.** Tested on Windows 11 Home; Windows 10 has not been tested.
- **Python 3.14** from [python.org](https://www.python.org/), for the Supervisor, the Bridge and the connector.
- **Optional:**
  - an **AI provider key**, only if you want the AI to write;
  - a **Gmail account** and **your own Google Cloud project**, only to create drafts or send through the API.
- **Nothing else is needed:** every piece is optional and Automato works without AI and without Gmail.

## Installation
```powershell
git clone [REPOSITORY LINK] Automato
cd Automato
python -I tools\setup_runtime.py
python -I tools\setup_gui.py
python -I tools\make_shortcut.py
```
| Script | What it does |
|---|---|
| `setup_runtime.py` | Downloads the official embedded Python from python.org, verifies the Authenticode signature of its executables and installs it in `%LOCALAPPDATA%\Automato\runtime`. The isolated processes use it. |
| `setup_gui.py` | Installs PySide6-Essentials in `%LOCALAPPDATA%\Automato\gui-libs`, checking hashes and signatures. |
| `make_shortcut.py` | Creates the desktop shortcut. |

> **Heads up:** run Automato from a regular Windows terminal (PowerShell or Terminal), not from the built-in terminal of another packaged application. If Windows redirects its AppData folder, Automato detects it and refuses to start.

## Getting started
1. Open Automato from the shortcut (or with `pythonw -I main.py`). The first time you will see the responsibility notice.
2. **AI (optional):** in *AI providers*, choose the company, save your key and pick a model from the real list for your key.
3. **Gmail (optional):** in *Settings → Gmail account*, connect your account with the client ID and secret of **your own** Google Cloud project. The step-by-step guide is on the screen itself.
4. Write a request in *Ask the AI*, review the draft and approve it.

The interface is available in Spanish and English. You choose it in *Settings → Language* (*Automatic* follows the Windows language) and it is applied when you restart Automato.

The terminal commands are optional (`python -I main.py help`).

## ⚠️ Send modes
With a Gmail account connected, in **Settings → What happens on approval** you choose between four modes:

1. **Draft with approval** (default): the email is left in Drafts and you send it yourself from Gmail.
2. **Approve = send:** when you approve it in Automato, it is sent.
3. **Manual emails without approval:** what you write yourself is sent automatically; what the AI writes still needs your approval.
4. **Everything without approval:** the AI's emails are also sent automatically, **with nobody reviewing them**.

**Mode 4 removes Automato's main protection.** Manipulated text, a model error or a badly written request can end up as an email sent from your account. Enabling it requires ticking an explicit checkbox, and these safeguards remain:
- an undo window (30 s by default);
- hourly and daily limits (10 and 50 by default);
- a **fixed cap of 400 sends per day** that is never exceeded (Gmail blocks at 500);
- immediate pause;
- an email with filter warnings is never sent automatically.

## Batch sending
1. **Import** an Excel (`.xlsx`) or CSV file in *Batch sending*, or download a template and fill it in. Automato tells you which row fails and why.
2. **Prepare** the send with a template or by asking the AI for an email for each row. The AI only sees the request and the columns you choose.
3. **Review** all the emails. Rows with warnings are approved one by one, and you can edit any of them.
4. **Approve.** Automato signs the list: the connector only sends what matches byte for byte, at its scheduled time and exactly once.
5. **Follow** the progress in *Sending in progress*: pause, resume or cancel.

Tables and batches are stored **encrypted** and are truly deleted (cryptographic erasure). All behaviors can be adjusted in *Settings → Batch sending*.

> **Law:** if you send commercial communications, anti-spam laws and data protection laws (such as the GDPR, or the law of your country) may require the recipients' consent. You are responsible for complying with them.

## Current limitations
What it **does not yet** do or has not been verified, plainly stated:

**Platform and installation**
- **Windows** only, and only tested on one machine running Windows 11 Home.
- There is no installer: it is installed with Python scripts from the terminal.
- The interface is available only in Spanish and English.

**Security**
- **It has not undergone an external audit (pentest).** Each phase closes with its own security review, fuzzing and attack tests.
- The known isolation limitations are documented in [docs/PHASE5_FINDINGS.md](docs/PHASE5_FINDINGS.md) (I1 to I5) and in [docs/ISOLATION_LIMITS.md](docs/ISOLATION_LIMITS.md). For example: a program running under your same Windows user can read the Credential Manager.
- With the "everything without approval" mode, a compromised Bridge could cause emails to be sent (I1).

**Email and Gmail**
- The API only works with **Gmail**. Each user needs **their own Google Cloud project**, because Automato does not ship Google credentials.
- With the `gmail.compose` permission, Automato **does not read your inbox**: it does not detect bounces that arrive as email, only API errors.
- It is not known whether Gmail's daily limit (500) applies equally through the API: Automato treats it as if it does.
- Opening the email in Gmail web or Outlook web leaves it in the browser history. This is a design decision.

**AI**
- Thoroughly tested with **NVIDIA NIM**. Anthropic has not been tested with a real key, and some models fail or return empty responses (see [docs/PHASE2_REPORT.md](docs/PHASE2_REPORT.md)).
- The AI cannot write links. If an email needs one, write it yourself.

**Batch sending**
- Batches only progress **while Automato is open**. When you close it, anything pending is paused.
- The AI writes at most 200 rows per batch (adjustable). With many rows, the review depends on your attention.
- The old `.xls` format is not supported (save it as `.xlsx`). Dates in Excel workbooks using the "1904 date system" (old Mac) are not interpreted correctly: those rows end up as errors.
- The batch screens are recent and have not yet been used with real sends.

## Tests
```powershell
python -I run_tests.py
python -I run_tests.py -k test_tables
python -I tools\fuzz.py 60
```
- `run_tests.py` runs the **631 tests**, which include real AppContainer isolation, simulated attacks and the headless interface.
- `-k` filters by name.
- `fuzz.py` fuzzes the readers (IPC, validation, policy, attachments, CSV and XLSX).

`tests/test_static_guards.py` makes sure no unreviewed network paths, processes, sends or content-bearing audit entries appear.

## Documentation
The technical documents in `docs/` are **in Spanish only**.

| Document | Contents |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Processes, flow, protocol and decisions |
| [THREAT_MODEL.md](docs/THREAT_MODEL.md) | Assets, attackers and defenses |
| [ATTACK_SURFACE.md](docs/ATTACK_SURFACE.md) | Attack surface map, including that of batches |
| [ISOLATION_LIMITS.md](docs/ISOLATION_LIMITS.md) | What is verified about the isolation and what is not |
| [PENTEST_GUIDE.md](docs/PENTEST_GUIDE.md) | Guide for anyone who wants to audit it |
| [PROVIDERS.md](docs/PROVIDERS.md) | AI providers |
| Closing reports | [Phase 1](docs/PHASE1_REPORT.md) · [Phase 2](docs/PHASE2_REPORT.md) · [Phase 3](docs/PHASE3_REPORT.md) · [Phase 4](docs/PHASE4_REPORT.md) · [Phase 5](docs/PHASE5_REPORT.md) · [Phase 6](docs/PHASE6_REPORT.md) |

## ⚠️ No warranty, use at your own risk
Automato is provided **"as is", without warranties of any kind**. Its author **accepts no responsibility** for what each person does with it: you are solely responsible for the emails you send, for whom you send them to, and for complying with the laws that apply to you (for example, the GDPR and anti-spam rules if you send commercial communications). This notice applies to the fullest extent permitted by law. The full text is in sections 7 and 8 of the [license](LICENSE).

## Authorship and license
- **Original creator:** Blocklight ([GitHub: Blocklight-1](https://github.com/Blocklight-1)).
- **Original repository:** [REPOSITORY LINK]
- **License:** [Apache License 2.0](LICENSE). You may use, modify and distribute it. If you redistribute Automato, with or without changes, you must keep the [NOTICE](NOTICE) file, which credits the original creator, and mark the files you have modified.

## Trademarks
Microsoft, Excel, Outlook and Windows are trademarks of Microsoft Corporation. Google and Gmail are trademarks of Google LLC. NVIDIA is a trademark of NVIDIA Corporation. Anthropic is a trademark of Anthropic, PBC. Thunderbird is a trademark of the Mozilla Foundation. Automato is an independent project and is not affiliated with, sponsored by, or endorsed by any of them.
