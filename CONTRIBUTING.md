# Contributing to Recall

Run the launcher once to install dependencies, then stop the server with Ctrl+C. Create a branch and work with the files under Examples. Use a temporary folder outside the repository for RECALL_HOME when testing local indexing.

| Area | Start here |
| --- | --- |
| Search, OCR and scanning | [engine.py](engine.py) |
| Local HTTP API and export | [app.py](app.py) |
| Interface and animation | [ui](ui) |
| Optional native window | [desktop](desktop) |
| Regression tests | [test_recall.py](test_recall.py) |

Run `python -m unittest -v` in the activated virtual environment. For frontend changes, launch Recall, index the examples, search for “vacation itinerary”, open a result and check the small-screen layout. For Rust changes, run `cargo check --manifest-path desktop/Cargo.toml` after installing Tauri prerequisites.

Keep search and processing local. Do not add analytics, upload private files or commit generated indexes. In pull requests, explain the user-visible change and list the checks you actually ran.
