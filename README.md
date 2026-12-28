# Urology GPT: MR/BD pilot

A training assistant for medical representatives and business development staff. It answers only
from a fixed set of papers and company documents, and links every answer to the exact sentences it used.

**Pilot only.** The papers are open-access stand-ins, not medically reviewed. Not for patient care.

## Run it (Windows)

```powershell
uv venv .venv --python 3.13
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.venv\Scripts\python.exe -m urogpt.fetch     # download the papers
.venv\Scripts\python.exe -m urogpt.ingest    # build the search database
.venv\Scripts\python.exe -m urogpt.app       # open http://127.0.0.1:8000
```

Without a Claude sign-in the app shows the best matching passages. For written answers:
`ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`

## How it works

1. `safety.py`: possible emergencies and side-effect reports get a fixed message. No model is involved.
2. `retrieve.py`: keyword and vector search, merged and reranked, filtered by role in the database.
3. `answer.py`: weak matches are refused. Otherwise Claude answers from the top 6 passages, and an
   answer with no citation is withheld.
4. `app.py`: the web page, plus a log of questions and ratings in `data/usage.db`.

## Current model: Qwen3.6 35B on the institute server
First time only: put `username@server` in `server/address.txt`, and this in `settings.json` (git ignores both):
`{"llm": "local", "url": "http://127.0.0.1:11500/v1", "model": "qwen3.6:35b-a3b", "extra": {"reasoning_effort": "none"}}`

1. Double-click `0 Connect to Qwen server.bat`, type the server password, and keep that window open.
2. Double-click `1 Start Urology GPT.bat`.

The connection is an encrypted SSH tunnel; the app refuses plain http to other computers. The model server
has no access key, so do not send confidential documents until its administrator confirms who can use and
log it. Last test (28 Dec 2026): 37 of 40 covered questions answered, 16 of 16 uncovered ones refused.

## Use an open model hosted by Groq
Copy `settings.example.json` to `settings.json` (ignored by git) and put the key there. Questions and the
matching passages are sent to Groq, so check that this is allowed before loading confidential documents.
The account used for testing allowed 100 requests a day and 8,000 tokens a minute per model.
Delete `settings.json` to go back to Claude.

## Use an open model on your own server

`server/uro.sh` installs a private Ollama without root and runs it on one free graphics card. It was
written for a server with driver 550 (CUDA 12.4): current vLLM releases need CUDA 13. It has not been
run on the real server yet. Get the server owner's permission first.

```text
scp server/uro.sh <user>@<server>:             copy the script (from this folder)
ssh <user>@<server>                            log in
bash uro.sh setup                              once: about 36 GB of downloads
bash uro.sh start | status | stop              afterwards
ssh -N -L 11500:127.0.0.1:11500 <user>@<server>   on this computer: keep the tunnel open
```

`settings.json` (ignored by git, see `settings.example.json`) selects the model. Restart the app after
changing it. To use Claude instead, delete it.

Ollama has no access key. Other people logged in to the server cannot read your questions through it,
but they could use or delete the models. That is acceptable for a pilot on public papers. Before
loading confidential Dhyota documents, move to a private server or one with an access key.

An open model has no built-in citations, so `local_llm.py` numbers every sentence and checks the
reply. An answer is withheld, and the passages shown instead, if it cites nothing, cites a sentence
that does not exist, or uses a number that is not in its cited sentences.

## Add company documents

1. Copy PDF or Word (.docx) files into the `documents` folder. Git ignores this folder.
2. Double-click `2 Update documents.bat` and read any line that starts with NOTE.
3. Restart the app with `1 Start Urology GPT.bat`.

Details are kept in `documents/documents.json`: title, year, who may see it (`audience`), and
`approved_by` / `approved_on`. Until both approval fields are filled in, the app labels the document
"not medically reviewed". Material for `patient` is refused without them.

Not read: scans without searchable text, password-protected files, old `.doc` files, pictures, charts,
and text boxes in Word. The first three are refused, with a message. A PDF page without text and Word
text boxes give a warning. Check doses and complex tables against the original.

Once Claude is connected, the passages that match a question are sent to Anthropic, including company
text. Check that this is allowed before adding confidential files.

## Add or replace papers

Edit `data/papers.json`, then run `fetch` and `ingest`. Only CC BY and CC0 papers are accepted.

## Check quality

```powershell
.venv\Scripts\python.exe -m pytest -q tests
.venv\Scripts\python.exe -m eval.run        # search
.venv\Scripts\python.exe -m eval.answers    # written answers; costs money with Claude
```

`eval/make_questions.py` holds the test questions.

## Before real use

- Add approved Dhyota documents, remove stand-ins you do not want, and have a doctor approve the test answers.
- Have a doctor and the pharmacovigilance lead approve the wording in `safety.py`.
- Add login. The app has none, so it listens on this computer only.
- Decide how long to keep `data/usage.db`. It stores every question.
- Claude Opus 5.6 needs 30-day data retention by Anthropic; confirm that suits company policy.
