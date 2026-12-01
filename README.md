# Churn404

A customer-churn dashboard for BancABC relationship managers, built for the 2026 BancABC hackathon.
It finds customers who are going quiet, ranks who to call first, and explains every number.
An assistant called Abby answers questions about each customer.

Everything runs on your own computer. Nothing is sent anywhere. The bank data is **not** in this repository,
so you need your own copy of `BancABC_2026.csv`.

## What you need

- **Python 3.10 or newer** from https://www.python.org/downloads/. On Windows, tick **"Add python.exe to PATH"** in the installer.
- The **BancABC_2026.csv** data file.
- Optional: [Ollama](https://ollama.com) if you want Abby to answer open questions with a local model.

## Setup on Windows

Open **Command Prompt** in the project folder (type `cmd` in the folder's address bar and press Enter), then run these one at a time.

**1. Install the libraries**

```
pip install -r requirements.txt
```

If `pip` is not recognised, use `py -m pip install -r requirements.txt` instead.

**2. Create your settings file**

```
copy settings.example.json settings.json
```

Open `settings.json` in Notepad and change `"salt"` to any private text. The salt is used to hide customer IDs.
`settings.json` is never uploaded to GitHub.

**3. Run the pipeline on the data**

```
set PYTHONUTF8=1
python pipeline.py "C:\path\to\BancABC_2026.csv"
```

Put your own path in the quotes, for example `C:\Users\You\Downloads\BancABC_2026.csv`.
This takes a few minutes. It creates an `output` folder with the scores. If you get an error, `py pipeline.py "..."` also works.

**4. Start the dashboard**

Double-click **Churn404-Windows.bat**. Your browser opens at http://127.0.0.1:8000.
Keep the black window open while you use it. Close it to stop.

**5. Create the first account**

On a fresh install, the **first person to sign up becomes the IT Administrator**. Other people
(relationship managers, marketing) request an account on the same page, and the administrator approves them.

## Setup on Mac or Linux

```
pip3 install -r requirements.txt
cp settings.example.json settings.json
python3 pipeline.py /path/to/BancABC_2026.csv
python3 launcher/launcher.py
```

## Abby and the local model (optional)

Abby already answers the main questions from the saved working without any model: the value score, why a customer
is on the list, revenue, offers, the risk working and what to say on the call.
For open questions she can use a small local model:

```
ollama pull qwen2.5:3b
```

Keep Ollama running while you use Churn404. Without it, Abby still works and lists what she can answer.

## Settings you may want to change

All in `settings.json`. Run `python pipeline.py "..."` again after changing any of these (except `daily_limit`).

| Setting | What it does |
| --- | --- |
| `daily_limit` | How many customers appear on each day's call list |
| `trace_limit` | How many customers per call type keep their full working. `0` means everyone. Use `1500` if the pipeline feels slow |
| `revenue.margin_pct`, `revenue.monthly_fee_usd` | Assumptions behind the revenue estimates. They are not bank figures |
| `ai_mode` | `smart` or `fast` for the local model |

## Troubleshooting

- **"Data file not found"**: pass the full path to the CSV, in quotes, after `pipeline.py`.
- **"Cannot find ...queue.csv"** when you double-click the launcher: run step 3 first.
- **`settings.json` not found**: do step 2.
- **Page looks old after an update**: press Ctrl+Shift+R.
- **Port 8000 is busy**: run `python launcher\launcher.py --port 8001`.
- **"No working was saved" for a customer**: set `trace_limit` to `0` and run the pipeline again.

## Project files

| File | Purpose |
| --- | --- |
| `pipeline.py` | Trains the model and scores every customer |
| `server.py` | Local web server and accounts |
| `rm_ai.py` | Abby, the relationship manager's assistant |
| `admin_ai.py`, `local_ai.py` | Assistants for the administrator and the shared local-model code |
| `assets/`, `*.html` | The pages |
| `launcher/` | One-click start for Windows, Mac and Linux |
