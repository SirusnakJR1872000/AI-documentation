## AI Documentation Generator (OpenRouter + DOCX Template)

This project generates a full documentation `.docx` using:
- your **notes / working**
- optional **code snippets**
- an **OpenRouter** model
- the master template in `master_sample/`

### Setup

- **Install deps**:

```bash
python -m pip install -r requirements.txt
```

- **Set your OpenRouter key**:
  - Copy `.env.example` to `.env`
  - At minimum set `OPENROUTER_API_KEY`

### Generate documentation

From the project root:

```bash
python generate_doc.py --title "My Project" --summary "What I built" --notes "My working steps..." --code path/to/file1.py --code path/to/file2.ts --out output\\MyDoc.docx
```

### Run the web UI (split input + preview + download)

```bash
python -m pip install -r requirements.txt
```

Set environment variables (PowerShell example):

```powershell
$env:OPENROUTER_API_KEY="YOUR_KEY"
$env:OPENROUTER_MODEL="openai/gpt-4.1-mini"
```

Or just put them in `.env` (recommended) and run the server normally.

Run the server:

```bash
python -m uvicorn server:app --reload --port 8000
```

Then open `http://localhost:8000`.

### Template used

Default template:
- `master_sample/Intelligent Automation & AI Transformation.docx`

Override with:

```bash
python generate_doc.py --template master_sample\\YourTemplate.docx --out output\\Doc.docx
```

