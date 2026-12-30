<div align="center">
  <img src="desktop/icons/icon.png" width="84" alt="Recall logo">
  <h1>RECALL</h1>
  <p><strong>Find a file from the part you remember.</strong></p>
  <p>Local semantic search · Screenshot OCR · Duplicate detection</p>
  <p><a href="#start-on-windows">Quick start</a> · <a href="#a-two-minute-tour">Demo searches</a> · <a href="#privacy-and-limits">Privacy</a> · <a href="CONTRIBUTING.md">Contribute</a> · <a href="LICENSE">MIT license</a></p>
</div>

> “Where did I save that screenshot about an internship?”

Recall reads the text inside screenshots and searches documents by meaning. Choose the folders it can index, preview a result and jump to the original. The bundled English embedding model runs on your CPU. After setup, search works offline without an account or API key.

## Inside Recall

```mermaid
flowchart TD
  A[Selected folders] --> B[Text extraction and OCR]
  B --> C[SQLite local index]
  B --> D[MiniLM embeddings]
  D --> E[FAISS similarity search]
  C --> F[Keyword and date matching]
  E --> G[Ranked results]
  F --> G
  G --> H[Preview and related files]
```

## Start on Windows

1. Extract the entire archive to a writable folder. Use 64-bit Python 3.12 with pip, the Python launcher and Tcl/Tk. If needed, get Python from https://www.python.org/downloads/windows/ and select Add Python to PATH.
2. Double-click **Start-Recall.bat**. The first launch downloads Python dependencies, including the OCR package, into a private virtual environment. The MiniLM model is already included. Keep the console open.
3. Your browser opens a local page. If it doesn't, use the address printed in the console. Click **Try sample files** or **Add folder**. Wait for indexing to finish before judging search results.
4. Stop the server with Ctrl+C in the console. Closing the browser tab alone leaves it running. Launch only one instance at a time.

On Linux or macOS, use Python 3.12, pip and venv, then run `sh start.sh` in this directory. Tk is optional for folder selection. Paste a full path if Browse is unavailable. Linux may need libGL, libgomp and Tk from the distribution. Windows DLL import errors may require the x64 Microsoft Visual C++ Redistributable.

## A two-minute tour

| Try | What to look for |
| --- | --- |
| vacation itinerary | Kyoto.md, even though those words don't occur in the notes |
| computer vision | A PDF on neural networks |
| screenshot of portfolio | Text found inside the internship image |
| PDF opened today | Use Open file on the PDF first |
| Duplicates | Budget.csv and Expenses.csv have identical bytes |
| Organize | Preview space, then create five unique copies from six samples in an outside folder |

Press Ctrl+K to search. Escape clears the query. Click a card for excerpts, related files, the extracted text and the location. Star files to pin them. Use Folders to remove the samples or review scan errors. The sample internship is fictional.

Dates include today, yesterday, last Tuesday, this week, last week, last month and YYYY-MM-DD. Weekdays mean the most recent prior occurrence. Weeks start on Monday. Date searches use modification time unless you say opened, read or viewed. Timeline shows up to 500 events, including the latest known modification per file and launch requests from Recall. It cannot reconstruct past OS activity or confirm that another program finished opening a file.

## How it works

- **Indexing** walks linked folders in the background at startup, on refresh and every five minutes while running. A timestamp and size check skips unchanged files. SHA-256 groups identical bytes. Interrupting a scan stops after the current file. A later scan resumes.
- **Extraction** uses PDFium, RapidOCR, Pillow and restricted XML parsing. PDF, PNG, JPG, JPEG, WebP, BMP, DOCX, PPTX, XLSX, TXT, MD, CSV, LOG, RST and selected source files are supported. Office extraction reads text and values without reconstructing layout or formulas.
- **Search** uses the bundled English MiniLM ONNX model, attention-mask mean pooling and normalized 384-dimensional embeddings. FAISS IndexFlatIP compares the query to filenames and overlapping passages. Lexical matches boost the score. Related files use passage vectors. The ranking is heuristic and can miss matches.
- **Summaries** select excerpts by word frequency and position. They quote the indexed text and can inherit OCR errors.
- **Organization** creates a new timestamped directory grouped by type and modification month. Existing originals stay put. Review errors before relying on a copy. Output files receive new filesystem timestamps.
- **Interface** uses plain JS, local icons and Canvas. The sunset responds to the pointer and respects reduced motion. The Python server binds to IPv4 loopback on a random port. Browser and optional Tauri modes share this UI.

## Privacy and limits

Only link trusted, locally stored folders. A cloud-synced folder can trigger downloads by your OS. Opening a file launches external software that may use the network. Recall itself needs no internet after installation. The local SQLite database at `~/.recall-local/index.sqlite` contains plain text, paths, previews, embeddings and launch history. It is **not encrypted**. Other processes with your account privileges may access it. Removing a folder drops its entries, without secure erasure. To reset everything, stop Recall and remove that database. Set RECALL_HOME to choose another private index directory.

Best for personal collections. Start with one folder. File size limit is 100 MiB and image limit is 40 MP. Skips dotfiles, symlink entries and some system and build directories. Reads up to 80 PDF pages, using OCR for textless pages among the first six. Text reads are capped at 300,000 bytes, Office XML at 24 MB, indexed text at 120,000 characters and semantic coverage at about 3,000 words per file. Lexical matching scans stored text. Image search understands recognized text and filenames, not unlabeled visual objects. Protected or damaged files may be searchable only by name. Large libraries take more memory and time.

## Development

Run `.venv\Scripts\python.exe -m unittest -v` on Windows or `.venv/bin/python -m unittest -v` on Unix after setup. Tests use an isolated temporary library. The Windows CI workflow also checks the Rust project when pushed to GitHub.

**Optional Tauri desktop window** — First run the normal setup, stop the server, install Rust stable and Tauri 2 system prerequisites for your OS, then run `cargo run --release --manifest-path desktop/Cargo.toml`. The Rust host starts the Python environment, restricts navigation to its loopback origin and terminates the child on exit. Let indexing and copying finish before closing. Keep the source folder and virtual environment together. This is a source launcher, not a standalone installer. Linux Chromium and Python were exercised during development. Windows installation and native compilation were not run.

## Credits

Original application code is MIT licensed. The bundled [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) tokenizer and onnx/model_quint8_avx2.onnx are distributed under Apache 2.0, included in model/LICENSE. Lucide SVGs are covered by ui/LICENSE-lucide. Installed packages retain their respective licenses.
