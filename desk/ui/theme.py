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

# The fonts are not bundled: each stack uses Source Serif 4 / Inter if installed, else the system fallbacks.
_CSS = Template("""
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

/* Streamlit sets `.css-xxx p { font-size: inherit }` inside every markdown container (specificity 0,1,1), which beats a
   bare `.sd-*` class and shrinks hero numbers to body size. Prefix with the container testid (0,2,0+) and use
   !important on the typography properties so the scale in spec 4a always wins. */
[data-testid="stMarkdownContainer"] p.sd-label { font-family: $sans !important; font-size: 13px !important;
  line-height: 1.4 !important; margin: 0 0 4px !important; color: $ink_muted; }
[data-testid="stMarkdownContainer"] p.sd-hero { font-family: $serif !important; font-size: 44px !important;
  line-height: 1.1 !important; margin: 0 !important; color: $ink; font-variant-numeric: tabular-nums; }
[data-testid="stMarkdownContainer"] p.sd-sub { font-family: $sans !important; font-size: 14px !important;
  line-height: 1.4 !important; margin: 6px 0 0 !important; color: $ink_muted; font-variant-numeric: tabular-nums; }
.sd-gain, [data-testid="stMarkdownContainer"] p.sd-gain { color: $gain !important; }
.sd-loss, [data-testid="stMarkdownContainer"] p.sd-loss { color: $loss !important; }
.sd-warn, [data-testid="stMarkdownContainer"] p.sd-warn { color: $warn !important; }
[data-testid="stMarkdownContainer"] p.sd-card-title { font-family: $sans !important; font-size: 18px !important;
  line-height: 1.3 !important; font-weight: 600; margin: 0 0 8px !important; color: $ink; }
[data-testid="stMarkdownContainer"] .sd-muted { font-size: 14px !important; color: $ink_muted; }
[data-testid="stMarkdownContainer"] .sd-body { font-size: 15px !important; line-height: 1.4 !important; color: $ink; }
.sd-list { margin: 0 0 12px; padding-left: 18px; }
.sd-list li { margin: 4px 0; }
.sd-list a, .sd-body a { color: $ink; text-decoration: underline; text-decoration-color: $hairline;
  text-underline-offset: 3px; }
[data-testid="stMarkdownContainer"] p.sd-status { font-size: 15px !important; color: $ink; margin: 0 0 20px !important; }
.sd-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 8px; vertical-align: middle; }
.sd-dot-gain { background: $gain; }
.sd-dot-warn { background: $warn; }
.sd-dot-loss { background: $loss; }
.sd-dot-muted { background: $benchmark; }
.sd-pill { display: inline-block; padding: 2px 10px; margin: 0 6px 8px 0; border-radius: 999px;
  border: 1px solid $hairline; font-size: 12px; color: $ink_muted; }
.sd-num { font-variant-numeric: tabular-nums; }
.sd-help { cursor: help; border-bottom: 1px dotted $hairline; }
.sd-help-icon { font-size: 0.85em; color: $ink_muted; }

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
