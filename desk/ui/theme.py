"""Design tokens and CSS from spec §4a. All styling lives here so a Streamlit upgrade is a one-file fix."""
from __future__ import annotations

from string import Template

import streamlit as st

TOKENS = {
    "bg": "#FAF8F5",
    "surface": "#FFFFFF",
    "ink": "#16161A",
    "ink_muted": "#6E6B66",
    "hairline": "#E9E5DF",
    "gain": "#1F7A55",
    "loss": "#B4432F",
    "warn": "#B98222",
    "benchmark": "#A9A49C",
}
SERIF = '"Source Serif 4", ui-serif, "New York", Georgia, serif'
SANS = '"Inter", -apple-system, BlinkMacSystemFont, system-ui, "Helvetica Neue", sans-serif'

_CSS = Template("""
@font-face { font-family: "Source Serif 4"; src: url("app/static/fonts/SourceSerif4-Variable.ttf") format("truetype");
  font-weight: 200 900; font-display: swap; }
@font-face { font-family: "Inter"; src: url("app/static/fonts/Inter-Variable.ttf") format("truetype");
  font-weight: 100 900; font-display: swap; }

html, body, .stApp, .stMarkdown, p, li, input, textarea, button, label { font-family: $sans; }
.stApp { background: $bg; color: $ink; }
.block-container, [data-testid="stMainBlockContainer"] { max-width: 960px; padding: 2rem 2rem 4rem; }
@media (max-width: 640px) {
  .block-container, [data-testid="stMainBlockContainer"] { padding: 1.25rem 1rem 3rem; }
}
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"],
header[data-testid="stHeader"] { display: none !important; }

h1, h2, h3 { font-family: $serif !important; font-weight: 500 !important; letter-spacing: -0.01em; color: $ink; }
h1 { font-size: 32px !important; }

[class*="st-key-card-"] { background: $surface; border: 1px solid $hairline; border-radius: 16px;
  padding: 24px 28px; margin-bottom: 16px; }

.sd-label { font-size: 13px; color: $ink_muted; margin: 0 0 4px; }
.sd-hero { font-family: $serif; font-size: 44px; line-height: 1.1; margin: 0; color: $ink;
  font-variant-numeric: tabular-nums; }
.sd-sub { font-size: 14px; margin: 6px 0 0; color: $ink_muted; font-variant-numeric: tabular-nums; }
.sd-gain { color: $gain !important; }
.sd-loss { color: $loss !important; }
.sd-warn { color: $warn !important; }
.sd-card-title { font-size: 18px; font-weight: 600; margin: 0 0 8px; color: $ink; }
.sd-muted { color: $ink_muted; font-size: 14px; }
.sd-body { font-size: 15px; line-height: 1.4; color: $ink; }
.sd-list { margin: 0 0 12px; padding-left: 18px; }
.sd-list li { margin: 4px 0; }
.sd-list a, .sd-body a { color: $ink; text-decoration: underline; text-decoration-color: $hairline;
  text-underline-offset: 3px; }
.sd-status { font-size: 15px; color: $ink; margin: 0 0 20px; }
.sd-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 8px; vertical-align: middle; }
.sd-dot-gain { background: $gain; }
.sd-dot-warn { background: $warn; }
.sd-dot-loss { background: $loss; }
.sd-dot-muted { background: $benchmark; }
.sd-pill { display: inline-block; padding: 2px 10px; margin: 0 6px 8px 0; border-radius: 999px;
  border: 1px solid $hairline; font-size: 12px; color: $ink_muted; }
.sd-num { font-variant-numeric: tabular-nums; }

[data-baseweb="tab-list"] { gap: 24px; border-bottom: 1px solid $hairline; }
[data-baseweb="tab"] { background: transparent !important; padding: 10px 0 !important; color: $ink_muted; }
[data-baseweb="tab"] p { font-size: 15px; }
[data-baseweb="tab"][aria-selected="true"] { color: $ink; }
[data-baseweb="tab-highlight"] { background-color: $ink !important; height: 2px !important; }
[data-baseweb="tab-border"] { display: none; }

.stButton > button, .stFormSubmitButton > button { border-radius: 999px; padding: 6px 20px; font-weight: 500;
  border: 1px solid $hairline; background: $surface; color: $ink; box-shadow: none; }
.stButton > button:hover, .stFormSubmitButton > button:hover { border-color: $ink; color: $ink; }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
  background: $ink !important; color: #FFFFFF !important; border-color: $ink !important; }
[data-testid="stDataFrame"] { border: 1px solid $hairline; border-radius: 12px; }
""")


def css() -> str:
    return _CSS.substitute(**TOKENS, serif=SERIF, sans=SANS)


def inject() -> None:
    st.markdown(f"<style>{css()}</style>", unsafe_allow_html=True)
