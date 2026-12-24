"""Design tokens and CSS (docs/ui_guidelines.md). All styling lives here so a Streamlit upgrade is a one-file fix."""
from __future__ import annotations

from string import Template

import streamlit as st

TOKENS = {
    "bg": "#FFFFFF",
    "surface": "#FFFFFF",
    "field": "#FFCE2E",      # the band at the top of every page
    "sunken": "#F2F2EE",
    "ink": "#15120A",        # also the stock's line in charts, so green and red stay reserved for outcomes
    "ink_muted": "#59544A",
    "hairline": "#DFDED7",
    "gain": "#0A7B4C",       # right picks, gains, "Yes"
    "gain_tint": "#DDF3E7",
    "loss": "#CC2D1D",       # wrong picks, losses, "No"
    "loss_tint": "#FCE6E2",
    "warn": "#8A5A00",
    "benchmark": "#8F8A7D",  # SPY, always
}
# Archivo is bundled in static/fonts (SIL Open Font License), so the dashboard never fetches a font from the internet.
# One variable file covers the condensed headlines and the normal-width text.
SANS = 'Archivo, "Helvetica Neue", Arial, sans-serif'
FONT_FILE = "archivo.woff2"

_CSS = Template("""
@font-face { font-family: Archivo; src: url("/app/static/fonts/$font_file") format("woff2");
  font-weight: 100 900; font-stretch: 62% 125%; font-display: swap; }
html, body, .stApp, .stMarkdown, [data-testid="stMarkdownContainer"], p, li, input, textarea, button, label { font-family: $sans; }
.stApp { background: $bg; color: $ink; }
[data-testid="stMain"] { overflow-x: hidden; }
.block-container, [data-testid="stMainBlockContainer"] { max-width: 1240px; padding: 0 32px 72px; }
@media (max-width: 640px) {
  .block-container, [data-testid="stMainBlockContainer"] { padding: 0 16px 48px; }
}
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"],
header[data-testid="stHeader"] { display: none !important; }

h1, h2, h3 { font-family: $sans !important; font-stretch: 75%; font-weight: 800 !important; color: $ink; }

/* The band: a full-width field of colour holding the menu and the main thing on the page. The oversized shadow paints
   the colour out to the screen's top and side edges and clip-path stops it at the band's bottom. After a practice guess the
   field itself turns green or red. */
.st-key-band { --field: $field; --on-field: $ink; background: var(--field); color: var(--on-field);
  box-shadow: 0 0 0 100vmax var(--field); clip-path: inset(-100vmax -100vmax 0); padding: 18px 0 44px; margin-bottom: 20px;
  transition: background-color .25s, box-shadow .25s; }
.st-key-band:has(.sd-won) { --field: $gain; --on-field: $surface; }
.st-key-band:has(.sd-lost) { --field: $loss; --on-field: $surface; }
@media (prefers-reduced-motion: reduce) { .st-key-band { transition: none; } }

.st-key-nav { gap: 4px 6px; margin-bottom: 26px; }
.sd-brand { font-stretch: 75%; font-size: 27px; font-weight: 850; letter-spacing: -0.02em; margin-right: 18px;
  white-space: nowrap; color: var(--on-field); }
.sd-points { font-size: 16px; font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; color: var(--on-field); }
.st-key-nav > :last-child { margin-left: auto; }
[class*="st-key-nav-"] a, [class*="st-key-nav-"] button { background: transparent !important; border-radius: 999px;
  padding: 8px 16px !important; min-height: 44px; border: 0 !important; }
[class*="st-key-nav-"] a *, [class*="st-key-nav-"] button * { color: var(--on-field) !important; font-size: 16px !important;
  font-weight: 600 !important; }
[class*="st-key-nav-"] a:hover, [class*="st-key-nav-"] button:hover {
  background: color-mix(in srgb, var(--on-field) 12%, transparent) !important; }
[class*="st-key-nav-on-"] a, [class*="st-key-nav-on-"] button { background: var(--on-field) !important; }
[class*="st-key-nav-on-"] a *, [class*="st-key-nav-on-"] button * { color: var(--field) !important; }
[data-testid="stPopoverBody"] { border-radius: 18px; border: 0; padding: 20px 14px 14px; min-width: 320px; }
[data-testid="stPopoverBody"] .sd-label { padding: 0 10px; }
[data-testid="stPopoverBody"] a { border-radius: 10px; padding: 8px 10px; }
[data-testid="stPopoverBody"] a:hover { background: $field; }
[data-testid="stPopoverBody"] a p { font-size: 14px; line-height: 1.35; color: $ink_muted; white-space: normal; }
[data-testid="stPopoverBody"] a strong { font-size: 17px; font-weight: 700; color: $ink; }

/* On the page, sections are ruled off like a sports page. On the band they become white panels. */
[class*="st-key-card-"] { border-top: 3px solid $ink; padding: 16px 0 28px; }
[class*="st-key-card-watch-"], [class*="st-key-card-run-"] { border-top: 1px solid $hairline; padding: 14px 0; }
[class*="st-key-panel-"] { background: $surface; color: $ink; border-radius: 22px; padding: 22px 24px; }

/* Streamlit sets `.css-xxx p { font-size: inherit }` inside every markdown container (specificity 0,1,1), which beats a
   bare `.sd-*` class and shrinks big numbers to body size. Prefix with the container testid (0,2,0+) and use
   !important on the typography properties so this scale always wins. */
[data-testid="stMarkdownContainer"] p.sd-question { font-size: clamp(54px, 7.4vw, 104px) !important; font-stretch: 66%;
  font-weight: 850; line-height: 0.97 !important; letter-spacing: -0.015em; margin: 0 0 6px !important;
  text-wrap: balance; color: var(--on-field, $ink); }
[data-testid="stMarkdownContainer"] p.sd-title { font-size: clamp(44px, 5.4vw, 72px) !important; font-stretch: 66%;
  font-weight: 850; line-height: 0.95 !important; letter-spacing: -0.015em; margin: 0 !important;
  text-wrap: balance; color: var(--on-field, $ink); }
[data-testid="stMarkdownContainer"] p.sd-lede { font-size: 18px !important; line-height: 1.45 !important;
  margin: 8px 0 0 !important; max-width: 62ch; color: var(--on-field, $ink); }
[data-testid="stMarkdownContainer"] p.sd-label { font-size: 14px !important; font-weight: 600;
  line-height: 1.4 !important; margin: 0 0 4px !important; color: $ink_muted; }
[data-testid="stMarkdownContainer"] p.sd-hero { font-size: clamp(40px, 5.6vw, 56px) !important; font-stretch: 70%;
  font-weight: 800; line-height: 1 !important; margin: 0 !important; color: $ink; font-variant-numeric: tabular-nums; }
[data-testid="stMarkdownContainer"] p.sd-sub { font-size: 15px !important;
  line-height: 1.4 !important; margin: 6px 0 0 !important; color: $ink_muted; font-variant-numeric: tabular-nums; }
.st-key-band > [data-testid] p.sd-label, .st-key-band .sd-stats p { color: var(--on-field) !important; }
.sd-gain, [data-testid="stMarkdownContainer"] p.sd-gain { color: $gain !important; }
.sd-loss, [data-testid="stMarkdownContainer"] p.sd-loss { color: $loss !important; }
.sd-warn, [data-testid="stMarkdownContainer"] p.sd-warn { color: $warn !important; }
[data-testid="stMarkdownContainer"] p.sd-card-title { font-size: 28px !important; font-stretch: 75%;
  line-height: 1.1 !important; font-weight: 800; margin: 0 0 8px !important; color: $ink; }
[data-testid="stMarkdownContainer"] .sd-muted { font-size: 15px !important; line-height: 1.45 !important; color: $ink_muted; }
[data-testid="stMarkdownContainer"] .sd-body { font-size: 16px !important; line-height: 1.5 !important; color: $ink; max-width: 78ch; }
.sd-list { margin: 0 0 12px; padding-left: 18px; }
.sd-list li { margin: 4px 0; }
.sd-list a, .sd-body a { color: $ink; text-decoration: underline; text-underline-offset: 3px; }
[data-testid="stMarkdownContainer"] p.sd-status { font-size: 15px !important; color: $ink; margin: 0 0 8px !important; }
.sd-dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 8px; vertical-align: middle; }
.sd-dot-gain { background: $gain; }
.sd-dot-warn { background: $warn; }
.sd-dot-loss { background: $loss; }
.sd-dot-muted { background: $benchmark; }
.sd-pill { display: inline-block; padding: 3px 11px; margin: 0 6px 8px 0; border-radius: 999px;
  background: $sunken; font-size: 13px; font-weight: 600; color: $ink; }
.sd-num { font-variant-numeric: tabular-nums; font-weight: 600; }
.sd-help { cursor: help; border-bottom: 1px dotted $benchmark; }
.sd-help-icon { font-size: 0.85em; color: $ink_muted; }

.stButton > button, .stFormSubmitButton > button { border-radius: 999px; min-height: 44px; padding: 6px 22px;
  border: 1.5px solid $ink; background: $surface; color: $ink; box-shadow: none; }
.stButton > button p, .stFormSubmitButton > button p { font-weight: 600; font-size: 16px; }
.stButton > button:hover, .stFormSubmitButton > button:hover { background: $field; border-color: $ink; color: $ink; }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
  background: $ink !important; color: $surface !important; border-color: $ink !important; }
[data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseButton-primaryFormSubmit"]:hover {
  background: $ink_muted !important; }
[data-testid="stExpander"] details { border: 0; border-top: 1px solid $hairline; border-radius: 0; }
[data-testid="stExpander"] summary { padding-left: 0; padding-right: 0; }
[data-testid="stExpander"] summary p { font-weight: 600; }

/* Streamlit pulls whatever follows a markdown block up by 1rem to hide the last paragraph's margin. These blocks
   set their own margins, so without this, headings and legends touch the element below. */
[data-testid="stMarkdownContainer"]:has(> .sd-score, > .sd-stats, > .sd-legend, > .sd-question, > .sd-title, > .sd-lede,
  > .sd-row, > .sd-clamp, > .sd-hero, > .sd-race, > .sd-brand, > .sd-points) { margin-bottom: 0 !important; }

/* The game. */
[class*="st-key-yes-"] button, [class*="st-key-no-"] button { min-height: 92px !important; border: 0 !important;
  border-radius: 22px !important; color: $surface !important; transition: transform .12s; }
[class*="st-key-yes-"] button { background: $gain !important; }
[class*="st-key-no-"] button { background: $loss !important; }
[class*="st-key-yes-"] button p, [class*="st-key-no-"] button p { font-size: 34px !important; font-stretch: 75%;
  font-weight: 800 !important; line-height: 1.05; }
[class*="st-key-yes-"] button:hover, [class*="st-key-no-"] button:hover { transform: translateY(-3px); }
[class*="st-key-yes-"] button:active, [class*="st-key-no-"] button:active { transform: none; }
@media (prefers-reduced-motion: reduce) { [class*="st-key-yes-"] button, [class*="st-key-no-"] button { transition: none; transform: none !important; } }
.st-key-practice-next button { min-height: 72px; border-radius: 22px; background: $surface !important; color: $ink !important;
  border-color: $surface !important; }
.st-key-practice-next button p { font-size: 26px; font-stretch: 75%; font-weight: 800; }
button:focus-visible, a:focus-visible { outline: 3px solid $ink !important; outline-offset: 3px; }

.st-key-featured-call button { background: transparent; border: 1.5px solid $ink; min-height: 40px; }
.st-key-featured-call button p { font-weight: 700; color: $ink; }
.st-key-featured-call button[aria-checked="true"] { background: $ink !important; }
.st-key-featured-call button[aria-checked="true"] p { color: $field !important; }

[data-variant="segmented_control"] { min-height: 40px; }
[data-variant="segmented_control"][aria-checked="true"] { background: $ink !important; border-color: $ink !important; }
[data-variant="segmented_control"][aria-checked="true"] p { color: $surface !important; font-weight: 600; }

[role="dialog"] { border-radius: 24px !important; }
[role="dialog"] [data-testid="stMarkdownContainer"] p.sd-question { font-size: 52px !important; }

.sd-stats, .sd-score { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 28px; }
.sd-stats { margin-top: 26px; }
.sd-chips { font-size: 17px; font-variant-numeric: tabular-nums; color: var(--on-field, $ink); display: flex; gap: 6px 22px; flex-wrap: wrap; }
.sd-ladder { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin: 4px 0 30px; }
.sd-rung { font-size: 15px; font-weight: 600; color: $ink_muted; }
.sd-rung small { display: block; font-weight: 400; font-size: 13px; }
.sd-rung-on { color: $ink; font-weight: 800; }
.sd-track { height: 16px; background: $sunken; overflow: hidden; margin-bottom: 8px; }
.sd-rung:first-child .sd-track { border-radius: 999px 0 0 999px; }
.sd-rung:last-child .sd-track { border-radius: 0 999px 999px 0; }
.sd-fill { height: 100%; background: $field; }
.sd-form { display: flex; gap: 4px; margin-top: 10px; }
.sd-pip { width: 14px; height: 14px; border-radius: 50%; }
.sd-pip-gain { background: $gain; }
.sd-pip-loss { box-shadow: inset 0 0 0 3px $loss; }
.sd-legend { display: flex; gap: 20px; flex-wrap: wrap; font-size: 16px; color: $ink_muted; font-variant-numeric: tabular-nums; }
.sd-legend b { color: $ink; }
.sd-key { display: inline-block; width: 18px; height: 4px; border-radius: 2px; margin-right: 8px; vertical-align: middle; }
.sd-key-stock { background: $ink; }
.sd-key-spy { background: $benchmark; }
[data-testid="stMarkdownContainer"] p.sd-clamp { font-size: 16px !important; line-height: 1.45 !important; color: $ink;
  margin: 0 !important; display: -webkit-box; -webkit-line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden; }
.sd-row { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 12px 0;
  border-top: 1px solid $hairline; font-size: 16px; color: $ink; font-variant-numeric: tabular-nums; }
.sd-row:first-child { border-top: 0; }
.sd-row small { display: block; font-size: 14px; color: $ink_muted; }
.sd-row .sd-end { text-align: right; flex: none; }
.sd-tag { display: inline-block; border-radius: 999px; padding: 3px 12px; font-size: 14px; font-weight: 700; }
.sd-tag-gain { background: $gain_tint; color: $gain; }
.sd-tag-loss { background: $loss_tint; color: $loss; }
.sd-tag-muted { background: $sunken; color: $ink_muted; }

/* The leaderboard race: bars grow right of the zero line for points won and left of it for points lost. */
.sd-race { display: grid; gap: 10px; margin-top: 26px; }
.sd-lane { display: grid; grid-template-columns: minmax(0, 230px) minmax(0, 1fr) 130px; gap: 18px; align-items: center;
  font-size: 18px; font-weight: 600; font-variant-numeric: tabular-nums; }
.sd-lane small { display: block; font-size: 14px; font-weight: 400; }
.sd-lane-end { font-size: 34px; font-stretch: 75%; font-weight: 800; text-align: right; line-height: 1; }
.sd-lane-road { position: relative; height: 46px; }
.sd-lane-bar { position: absolute; top: 0; bottom: 0; min-width: 4px; border-radius: 6px; background: $surface; }
.sd-lane-you .sd-lane-bar { background: $ink; }
.sd-lane-you { font-weight: 850; }
@media (max-width: 640px) {
  .st-key-nav > :first-child { flex: 1 1 100% !important; }
  .st-key-nav > :last-child { display: none; }
  .st-key-nav { gap: 0; margin-bottom: 18px; }
  [class*="st-key-nav-"] a, [class*="st-key-nav-"] button { padding: 8px 7px !important; }
  [class*="st-key-nav-"] a *, [class*="st-key-nav-"] button * { font-size: 15px !important; }
  .sd-lane { grid-template-columns: minmax(0, 1fr) auto; gap: 4px 12px; }
  .sd-lane-road { grid-column: 1 / -1; grid-row: 2; height: 22px; }
  .sd-lane-end { font-size: 26px; }
  .sd-ladder { grid-template-columns: 1fr; }
  .sd-rung { display: none; }
  .sd-rung-on { display: block; }
  .sd-rung .sd-track { border-radius: 999px !important; }
  .sd-score { grid-template-columns: 1fr 1fr; gap: 20px; }
  [class*="st-key-panel-"] { padding: 18px 16px; }
  [class*="st-key-yes-"] button, [class*="st-key-no-"] button { min-height: 72px !important; }
}

[data-testid="stDataFrame"] { border: 0; }
""")


def css() -> str:
    return _CSS.substitute(**TOKENS, sans=SANS, font_file=FONT_FILE)


def inject() -> None:
    st.markdown(f"<style>{css()}</style>", unsafe_allow_html=True)
