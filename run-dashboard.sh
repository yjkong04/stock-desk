#!/bin/sh
cd "$(dirname "$0")" && exec uv run streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false "$@"
