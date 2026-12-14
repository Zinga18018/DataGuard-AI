# DataGuard-AI

A local data-profiling prototype for CSV and Excel files. It combines pandas and ydata-profiling reports with Ollama-generated suggestions for data-cleaning code. The repository contains a Streamlit interface and a separate FastAPI backend; it does not include the previously documented `index.html` frontend.

## Review-only suggestions

DataGuard profiles data and shows Ollama suggestions without executing generated or user-provided Python. The Streamlit code-application controls have been removed. The former API endpoint `POST /apply-fix` always returns HTTP 410; profile uploads and `POST /get-recommendations` still work.

Use only disposable, non-sensitive data in local development. This change does not make the app production-ready. Profiling reports can contain source values, so treat uploads, generated reports, and downloads accordingly.

## Local setup

Create a fresh environment rather than reusing the committed `.venv`:

```bash
git clone https://github.com/Zinga18018/DataGuard-AI.git
cd DataGuard-AI
python -m venv .venv-local
source .venv-local/bin/activate
python -m pip install -r requirements.txt
```

On Windows, activate with `.venv-local\Scripts\activate`. The requirements are unpinned. Excel `.xlsx` support also needs `openpyxl`, which is not listed in the requirements file.

For AI suggestions, provision Ollama and its `mistral` model separately. The code sends requests to `http://localhost:11434/api/generate`; provisioning a model requires a download and sufficient local resources. Both interfaces return model-generated code as untrusted text for review only.

Choose an interface from the repository root:

```bash
# Streamlit interface
python -m streamlit run app.py --server.address 127.0.0.1

# Or the separate FastAPI backend
python -m uvicorn api:app --host 127.0.0.1 --port 8000
```

The API documentation is at `http://127.0.0.1:8000/docs`. The Streamlit interface handles uploads, profiling, suggestions, and exports itself; it is not a frontend for that API.

## Source map and limits

- [app.py](app.py): Streamlit upload, profiling, review, and report download paths.
- [ai_integration.py](ai_integration.py): Ollama suggestions and their read-only display.
- [api.py](api.py): upload, profile, recommendation, and retired fix endpoints.
- [requirements.txt](requirements.txt): declared Python dependencies.

HTML report export is implemented. PDF export additionally imports `pdfkit` (not declared) and uses a hard-coded Windows `wkhtmltopdf` executable path; installing the tool on `PATH` alone does not make this portable.

Install `httpx` in the development environment, then run the regression tests with `python -m unittest -v`. There is no benchmark establishing large-dataset performance, correctness of suggested fixes, or secure isolation. Existing sample files and profiling reports are not documented as a vetted synthetic fixture. No project license file is included at the repository root.
