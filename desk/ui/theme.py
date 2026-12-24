"""Design tokens and CSS (docs/ui_guidelines.md). All styling lives here so a Streamlit upgrade is a one-file fix."""
from __future__ import annotations

from string import Template

import streamlit as st

TOKENS = {
    "bg": "#FFFFFF",
    "surface": "#FFFFFF",
    "sunken": "#F4F6F5",
    "ink": "#0E1513",
    "ink_muted": "#5D6764",
    "hairline": "#E3E8E6",
    "gain": "#08835A",       # right picks, gains, "Yes"
    "gain_tint": "#E4F5ED",
    "loss": "#C8322B",       # wrong picks, losses, "No"
    "loss_tint": "#FCEBEA",
    "warn": "#96660A",
    "series": "#2747D8",     # the stock or your portfolio in charts; green and red stay reserved for outcomes
    "benchmark": "#8A938F",  # SPY, always
}
DISPLAY = '"Avenir Next Condensed", "Roboto Condensed", "Helvetica Neue", "Arial Narrow", sans-serif'
SANS = '"Inter", -apple-system, BlinkMacSystemFont, system-ui, "Helvetica Neue", sans-serif'

# The fonts are not bundled. Avenir Next Condensed ships with macOS; elsewhere each stack falls back to a system font.
_CSS = Template("""
html, body, .stApp, .stMarkdown, [data-testid="stMarkdownContainer"], p, li, input, textarea, button, label { font-family: $sans; }
.stApp { background: $bg; color: $ink; }
.block-container, [data-testid="stMainBlockContainer"] { max-width: 1120px; padding: 1.5rem 2rem 4rem; }
@media (max-width: 640px) {
  .block-container, [data-testid="stMainBlockContainer"] { padding: 1.25rem 1rem 3rem; }
}
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"],
header[data-testid="stHeader"] { display: none !important; }

h1, h2, h3 { font-family: $display !important; font-weight: 700 !important; letter-spacing: -0.01em; color: $ink; }
h1 { font-size: 30px !important; padding: 0 !important; }

[class*="st-key-card-"] { background: $surface; border: 1px solid $hairline; border-radius: 14px;
  padding: 20px 22px; margin-bottom: 12px; }

/* Streamlit sets `.css-xxx p { font-size: inherit }` inside every markdown container (specificity 0,1,1), which beats a
   bare `.sd-*` class and shrinks hero numbers to body size. Prefix with the container testid (0,2,0+) and use
   !important on the typography properties so the scale in spec 4a always wins. */
[data-testid="stMarkdownContainer"] p.sd-label { font-family: $sans !important; font-size: 13px !important;
  line-height: 1.4 !important; margin: 0 0 4px !important; color: $ink_muted; }
[data-testid="stMarkdownContainer"] p.sd-hero { font-family: $display !important; font-size: 40px !important;
  font-weight: 700; line-height: 1.1 !important; margin: 0 !important; color: $ink; font-variant-numeric: tabular-nums; }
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

[data-baseweb="tab-list"] { gap: 22px; border-bottom: 1px solid $hairline; }
[data-baseweb="tab"] { background: transparent !important; padding: 10px 0 !important; color: $ink_muted; }
[data-baseweb="tab"] p { font-size: 15px; font-weight: 600; }
[data-baseweb="tab"][aria-selected="true"] { color: $ink; }
[data-baseweb="tab-highlight"] { background-color: $ink !important; height: 2px !important; }
[data-baseweb="tab-border"] { display: none; }

.stButton > button, .stFormSubmitButton > button { border-radius: 999px; padding: 6px 20px; font-weight: 500;
  border: 1px solid $hairline; background: $surface; color: $ink; box-shadow: none; }
.stButton > button:hover, .stFormSubmitButton > button:hover { border-color: $ink; color: $ink; }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
  background: $ink !important; color: #FFFFFF !important; border-color: $ink !important; }

/* Streamlit pulls whatever follows a markdown block up by 1rem to hide the last paragraph's margin. These blocks
   set their own margins, so without this, headings and legends touch the element below. */
[data-testid="stMarkdownContainer"]:has(> .sd-score, > .sd-chips, > .sd-market, > .sd-legend, > .sd-question,
  > .sd-row, > .sd-verdict, > .sd-clamp, > .sd-hero) { margin-bottom: 0 !important; }

/* The game: score bar, market cards, Yes/No buttons, result rows. */
.sd-bar { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }
.sd-brand { font-family: $display; font-size: 28px; font-weight: 700; letter-spacing: -0.02em; color: $ink; }
.sd-chips { display: flex; gap: 8px; flex-wrap: wrap; }
.sd-chip { background: $sunken; border-radius: 999px; padding: 6px 14px; font-size: 14px; color: $ink_muted;
  font-variant-numeric: tabular-nums; }
.sd-chip b { color: $ink; font-weight: 600; }
.sd-score { display: grid; grid-template-columns: 1.6fr 1fr 1fr 1fr; gap: 24px; }
.sd-score .sd-hero { white-space: nowrap; }
@media (max-width: 760px) {
  .sd-score { grid-template-columns: 1fr 1fr; }
  [data-testid="stMarkdownContainer"] .sd-score p.sd-hero { font-size: 28px !important; }
}
.sd-track { height: 8px; border-radius: 999px; background: $sunken; overflow: hidden; margin-top: 10px; }
.sd-fill { height: 100%; border-radius: 999px; background: $gain; }
.sd-market { display: flex; gap: 12px; align-items: center; min-height: 52px; }
.sd-tile { flex: none; min-width: 48px; height: 48px; padding: 0 8px; border-radius: 10px; background: $ink; color: $surface;
  display: flex; align-items: center; justify-content: center; font-family: $display; font-weight: 700; font-size: 16px; }
[data-testid="stMarkdownContainer"] p.sd-eyebrow { font-size: 12px !important; font-weight: 600; color: $ink_muted;
  margin: 0 !important; }
[data-testid="stMarkdownContainer"] p.sd-question { font-family: $display !important; font-size: 24px !important;
  font-weight: 700; line-height: 1.15 !important; margin: 0 !important; color: $ink; }
.sd-legend { display: flex; gap: 18px; font-size: 13px; color: $ink_muted; font-variant-numeric: tabular-nums; }
.sd-legend b { color: $ink; }
.sd-key { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px; }
.sd-key-stock { background: $series; }
.sd-key-spy { background: $benchmark; }
[data-testid="stMarkdownContainer"] p.sd-clamp { font-size: 14px !important; line-height: 1.45 !important; color: $ink;
  margin: 0 !important; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.sd-row { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 11px 0;
  border-top: 1px solid $hairline; font-size: 14px; color: $ink; font-variant-numeric: tabular-nums; }
.sd-row:first-child { border-top: 0; }
.sd-row small { display: block; font-size: 12.5px; color: $ink_muted; }
.sd-row .sd-end { text-align: right; flex: none; }
.sd-row-you { font-weight: 700; }
.sd-tag { display: inline-block; border-radius: 6px; padding: 2px 8px; font-size: 12.5px; font-weight: 600; }
.sd-tag-gain { background: $gain_tint; color: $gain; }
.sd-tag-loss { background: $loss_tint; color: $loss; }
.sd-tag-muted { background: $sunken; color: $ink_muted; }
.sd-verdict { border-radius: 12px; padding: 14px 18px; }
.sd-verdict-gain { background: $gain_tint; }
.sd-verdict-loss { background: $loss_tint; }

[class*="st-key-yes-"] button { background: $gain_tint; color: $gain; border-color: transparent; font-weight: 600; border-radius: 999px; }
[class*="st-key-yes-"] button:hover, [class*="st-key-yes-"] button:focus-visible { background: $gain; color: $surface;
  border-color: $gain; }
[class*="st-key-no-"] button { background: $loss_tint; color: $loss; border-color: transparent; font-weight: 600; border-radius: 999px; }
[class*="st-key-no-"] button:hover, [class*="st-key-no-"] button:focus-visible { background: $loss; color: $surface;
  border-color: $loss; }
button:focus-visible { outline: 2px solid $series !important; outline-offset: 2px; }

[data-testid="stDataFrame"] { border: 1px solid $hairline; border-radius: 12px; }
""")


def css() -> str:
    return _CSS.substitute(**TOKENS, display=DISPLAY, sans=SANS)


def inject() -> None:
    st.markdown(f"<style>{css()}</style>", unsafe_allow_html=True)
