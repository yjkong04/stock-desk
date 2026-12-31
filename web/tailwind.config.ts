import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        ink: "#0f1720",
        paper: "#f7f4ef",
        rule: "#d6d0c6",
        accent: "#0b5fff",
        beat: "#0f7a45",
        trail: "#b42318",
        mute: "#5c6570",
      },
      fontFamily: {
        display: ["\"Source Serif 4\"", "Georgia", "serif"],
        sans: ["\"IBM Plex Sans\"", "Helvetica Neue", "Arial", "sans-serif"],
        mono: ["\"IBM Plex Mono\"", "ui-monospace", "monospace"],
      },
      boxShadow: {
        soft: "0 1px 0 rgba(15, 23, 32, 0.06)",
      },
    },
  },
  plugins: [],
};

export default config;
