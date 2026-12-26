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
    "benchmark": "#2747D8",  # SPY, or the rival you are compared with; the first line in a chart is `gain` green
    "quiet": "#8A938F",      # dots and rules that carry no meaning
}
# Archivo is bundled in static/fonts (SIL Open Font License), so the dashboard never fetches a font from the internet.
# One variable file covers the condensed headings and the normal-width text.
SANS = 'Archivo, "Helvetica Neue", Arial, sans-serif'
FONT_FILE = "archivo.woff2"

_CSS = Template("""
@font-face { font-family: Archivo; src: url("/app/static/fonts/$font_file") format("woff2");
  font-weight: 100 900; font-stretch: 62% 125%; font-display: swap; }
html, body, .stApp, .stMarkdown, [data-testid="stMarkdownContainer"], p, li, input, textarea, button, label { font-family: $sans; }
.stApp { background: $bg; color: $ink; }
.block-container, [data-testid="stMainBlockContainer"] { max-width: 1240px; padding: 14px 28px 64px; }
@media (max-width: 640px) {
  .block-container, [data-testid="stMainBlockContainer"] { padding: 1.25rem 1rem 3rem; }
}
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"],
header[data-testid="stHeader"] { display: none !important; }

h1, h2, h3 { font-family: $sans !important; font-stretch: 72%; font-weight: 700 !important; letter-spacing: -0.01em; color: $ink; }
h1 { font-size: 30px !important; padding: 0 !important; }

[class*="st-key-card-"] { background: $surface; border: 1px solid $hairline; border-radius: 14px;
  padding: 20px 22px; margin-bottom: 12px; }

/* Streamlit sets `.css-xxx p { font-size: inherit }` inside every markdown container (specificity 0,1,1), which beats a
   bare `.sd-*` class and shrinks hero numbers to body size. Prefix with the container testid (0,2,0+) and use
   !important on the typography properties so the scale in spec 4a always wins. */
[data-testid="stMarkdownContainer"] p.sd-label { font-family: $sans !important; font-size: 13px !important;
  line-height: 1.4 !important; margin: 0 0 4px !important; color: $ink_muted; }
[data-testid="stMarkdownContainer"] p.sd-hero { font-family: $sans !important; font-stretch: 72%; font-size: 40px !important;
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
.sd-dot-muted { background: $quiet; }
.sd-pill { display: inline-block; padding: 2px 10px; margin: 0 6px 8px 0; border-radius: 999px;
  border: 1px solid $hairline; font-size: 12px; color: $ink_muted; }
.sd-num { font-variant-numeric: tabular-nums; }
.sd-help { cursor: help; border-bottom: 1px dotted $hairline; }
.sd-help-icon { font-size: 0.85em; color: $ink_muted; }

.stButton > button, .stFormSubmitButton > button { border-radius: 999px; padding: 6px 20px; font-weight: 500;
  border: 1px solid $hairline; background: $surface; color: $ink; box-shadow: none; }
.stButton > button:hover, .stFormSubmitButton > button:hover { border-color: $ink; color: $ink; }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
  background: $ink !important; color: #FFFFFF !important; border-color: $ink !important; }

/* Streamlit pulls whatever follows a markdown block up by 1rem to hide the last paragraph's margin. These blocks
   set their own margins, so without this, headings and legends touch the element below. */
[data-testid="stMarkdownContainer"]:has(> .sd-score, > .sd-head, > .sd-title, > .sd-big, > .sd-row-name, > .sd-cols, > .sd-place, > .sd-option, > .sd-snap, > .sd-payout, > .sd-ticket-q, > .sd-brand, > .sd-chip, > .sd-chips, > .sd-market, > .sd-legend, > .sd-question,
  > .sd-row, > .sd-verdict, > .sd-clamp, > .sd-hero) { margin-bottom: 0 !important; }

/* The game: score bar, market cards, Yes/No buttons, result rows. */
/* Header: brand and main pages on one line, a hairline under it. The open page is ink, the others grey. */
.st-key-nav { gap: 4px 22px; padding-bottom: 12px; margin-bottom: 14px; position: relative; }
.st-key-nav::after { content: ""; position: absolute; bottom: 0; left: 50%; width: 100vw; margin-left: -50vw;
  border-bottom: 1px solid $hairline; }
.sd-brand { font-size: 27px; font-stretch: 80%; font-weight: 800; letter-spacing: -0.02em; color: $gain; white-space: nowrap; }
[class*="st-key-nav-"] a, [class*="st-key-nav-"] button { background: transparent !important; border: 0 !important;
  padding: 0 !important; min-height: 40px; }
[class*="st-key-nav-"] a *, [class*="st-key-nav-"] button * { font-size: 15px !important; font-weight: 500 !important;
  color: $ink_muted !important; }
[class*="st-key-nav-"] a:hover *, [class*="st-key-nav-"] button:hover *, [class*="st-key-nav-on-"] a *,
[class*="st-key-nav-on-"] button * { color: $ink !important; }
[class*="st-key-nav-on-"] a *, [class*="st-key-nav-on-"] button * { font-weight: 700 !important; }
.st-key-nav > :last-child { margin-left: auto; }
[class*="st-key-card-research-notes"]:has(textarea:focus) .sd-saved { display: none; }
[data-testid="stPopoverBody"] { border-radius: 16px; border: 1px solid $hairline; padding: 16px 12px 10px; min-width: 310px; }
[data-testid="stPopoverBody"] .sd-label { padding: 0 10px; }
[data-testid="stPopoverBody"] a { border-radius: 10px; padding: 7px 10px; }
[data-testid="stPopoverBody"] a:hover { background: $sunken; }
[data-testid="stPopoverBody"] a p { font-size: 13px; line-height: 1.35; color: $ink_muted; white-space: normal; }
[data-testid="stPopoverBody"] a strong { font-size: 15px; font-weight: 600; color: $ink; }
[data-testid="stMarkdownContainer"] p.sd-title { font-stretch: 72%; font-size: 30px !important; font-weight: 700;
  letter-spacing: -0.01em; line-height: 1.15 !important; margin: 0 !important; color: $ink; }

/* A market page: tile and question, chart, digest line, rows of calls, and the ticket beside them. */
.sd-head { display: flex; gap: 16px; align-items: center; }
.sd-head .sd-tile { width: 68px; height: 68px; border-radius: 16px; font-size: 21px; background: $ink; }
.sd-head .sd-tile-long { width: auto; padding: 0 12px; }
[data-testid="stMarkdownContainer"] p.sd-big { font-stretch: 72%; font-size: 24px !important; font-weight: 700;
  line-height: 1.1 !important; margin: 0 !important; color: $ink; font-variant-numeric: tabular-nums; }
[class*="st-key-row-"] { border-top: 1px solid $hairline; padding: 11px 0; }
[class*="st-key-row-"] p { margin: 0 !important; }
[class*="st-key-row-on-"] .sd-row-name { font-weight: 700; }
.sd-row-name { font-size: 15px; color: $ink; }
.sd-row-name small { display: block; font-size: 13px; font-weight: 400; color: $ink_muted; }
[data-testid="stMarkdownContainer"] p.sd-cols { font-size: 13px !important; color: $ink_muted; }
.st-key-row-head { padding: 9px 0; }
[class*="st-key-row-"] button p { font-size: 15px; font-weight: 600; }
.st-key-play-digest details { border: 0 !important; border-top: 1px solid $hairline !important; border-radius: 0 !important; }
.st-key-play-digest summary { padding-left: 0; padding-right: 0; }
.st-key-play-digest summary p { font-size: 15px; }
[class*="st-key-range-"] button { border: 0 !important; background: transparent !important; padding: 4px 9px !important; min-height: 32px; }
[class*="st-key-range-"] button p { font-size: 13px; font-weight: 600; color: $quiet; }
[class*="st-key-range-"] button[aria-checked="true"] p { color: $ink !important; }
.st-key-ticket { border: 1px solid $hairline; border-radius: 16px; padding: 18px; background: $surface; }
.st-key-ticket-side [data-testid="stButtonGroup"] > div { gap: 8px; }
.st-key-ticket .sd-row { padding: 8px 0; font-size: 13.5px; gap: 10px; }
.st-key-ticket .sd-row > :first-child { white-space: nowrap; }
.st-key-ticket-side button { flex: 1; min-height: 38px; border-color: $hairline; }
.st-key-ticket-side button p { font-weight: 600; }
.st-key-ticket-side button[aria-checked="true"] p { color: $surface !important; }
.st-key-ticket:has(.sd-side-yes) .st-key-ticket-side button[aria-checked="true"] { background: $gain !important; border-color: $gain !important; }
.st-key-ticket:has(.sd-side-no) .st-key-ticket-side button[aria-checked="true"] { background: $loss !important; border-color: $loss !important; }
[class*="st-key-lock-"] button { background: $gain !important; border-color: $gain !important; min-height: 46px; }
.sd-ticket-q { display: flex; gap: 10px; align-items: center; margin-top: 4px; }
.sd-ticket-q .sd-tile { min-width: 34px; height: 30px; font-size: 13px; border-radius: 8px; }
.sd-payout { display: flex; justify-content: space-between; align-items: flex-end; font-size: 13px; color: $ink_muted; }
.sd-payout b { font-size: 30px; font-stretch: 72%; font-weight: 700; line-height: 1; color: $gain; }
.sd-payout b.sd-total { color: $ink; }

/* Leaderboard columns, and option rows with a bar as long as the number they show. */
.sd-place { display: flex; align-items: center; gap: 12px; padding: 10px 0; font-size: 15px; color: $ink; }
.sd-place > :first-child { width: 14px; color: $ink_muted; font-size: 13px; }
.sd-place > :last-child { margin-left: auto; font-weight: 600; font-variant-numeric: tabular-nums; }
.sd-face { flex: none; width: 30px; height: 30px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 700; color: $ink; background: $sunken; }
.sd-place-you { font-weight: 700; }
.sd-place-you .sd-face { background: $gain; color: $surface; }
.sd-option { display: flex; align-items: center; gap: 14px; padding: 8px 0; font-size: 15px; color: $ink; }
.sd-option > :first-child { flex: 1; min-width: 0; }
.sd-option small { font-size: 13px; color: $ink_muted; font-variant-numeric: tabular-nums; }
.sd-bar { height: 2px; margin-top: 5px; background: $gain; border-radius: 2px; }
.sd-chance { min-width: 66px; text-align: center; padding: 5px 0; border: 1px solid $hairline; border-radius: 999px;
  font-weight: 600; font-variant-numeric: tabular-nums; }
.sd-snap { display: grid; grid-template-columns: repeat(auto-fit, minmax(90px, 1fr)); gap: 12px; font-size: 13px; color: $ink_muted; }
.sd-snap b { display: block; font-size: 16px; font-weight: 600; color: $ink; font-variant-numeric: tabular-nums; }
.sd-snap small { font-size: 12.5px; }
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
  display: flex; align-items: center; justify-content: center; font-family: $sans; font-stretch: 72%; font-weight: 700; font-size: 16px; }
[data-testid="stMarkdownContainer"] p.sd-eyebrow { font-size: 12px !important; font-weight: 600; color: $ink_muted;
  margin: 0 !important; }
[data-testid="stMarkdownContainer"] p.sd-question { font-family: $sans !important; font-stretch: 72%; font-size: 24px !important;
  font-weight: 700; line-height: 1.15 !important; margin: 0 !important; color: $ink; }
.sd-legend { display: flex; gap: 18px; font-size: 13px; color: $ink_muted; font-variant-numeric: tabular-nums; }
.sd-legend b { color: $ink; }
.sd-key { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px; }
.sd-key-stock { background: $gain; }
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
.sd-tag-warn { background: $sunken; color: $warn; }
.sd-tag-muted { background: $sunken; color: $ink_muted; }
.sd-verdict { border-radius: 12px; padding: 14px 18px; }
.sd-verdict-gain { background: $gain_tint; }
.sd-verdict-loss { background: $loss_tint; }

[class*="st-key-yes-"] button { background: $surface; color: $gain; border-color: $hairline; font-weight: 600; border-radius: 999px; }
[class*="st-key-yes-"] button:hover, [class*="st-key-yes-"] button:focus-visible { background: $gain; color: $surface;
  border-color: $gain; }
[class*="st-key-no-"] button { background: $surface; color: $loss; border-color: $hairline; font-weight: 600; border-radius: 999px; }
[class*="st-key-no-"] button:hover, [class*="st-key-no-"] button:focus-visible { background: $loss; color: $surface;
  border-color: $loss; }
button:focus-visible { outline: 2px solid $benchmark !important; outline-offset: 2px; }

@media (max-width: 640px) {
  .st-key-nav { gap: 0 14px; }
  .st-key-nav > :first-child { flex: 1 1 100% !important; }
  .st-key-nav > :last-child { display: none; }
  [class*="st-key-row-"] [data-testid="stHorizontalBlock"] { flex-wrap: wrap; gap: 8px 12px; }
  [class*="st-key-row-"] [data-testid="stColumn"] { min-width: 0 !important; flex: 1 1 42% !important; }
  .sd-head .sd-tile { width: 54px; height: 54px; font-size: 17px; border-radius: 12px; }
  .sd-head .sd-tile-long { width: auto; }
  .sd-row > :first-child { flex: 1 1 50%; min-width: 0; }
  .sd-row .sd-end { flex: 0 1 auto; max-width: 50%; }
  .sd-option { flex-wrap: wrap; gap: 4px 14px; }
  .sd-option > :first-child { flex: 1 1 100%; }
  .sd-option > small { flex: 1; }
}

[data-testid="stDataFrame"] { border: 1px solid $hairline; border-radius: 12px; }
""")


def css() -> str:
    return _CSS.substitute(**TOKENS, sans=SANS, font_file=FONT_FILE)


def inject() -> None:
    st.markdown(f"<style>{css()}</style>", unsafe_allow_html=True)
