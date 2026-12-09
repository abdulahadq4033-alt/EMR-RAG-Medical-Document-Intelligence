import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Inter"', '"Noto Sans"', "system-ui", "sans-serif"],
        serif: ['"Noto Serif JP"', "Georgia", "serif"],
      },
      colors: {
        sakura: {
          bg: "var(--sakura-bg)",
          secondary: "var(--sakura-bg-secondary)",
          accent: "var(--sakura-accent)",
          dark: "var(--sakura-accent-dark)",
          text: "var(--sakura-text)",
          muted: "var(--sakura-text-muted)",
          border: "var(--sakura-border)",
          surface: "var(--sakura-surface)",
        },
        status: {
          success: "var(--status-success)",
          "success-bg": "var(--status-success-bg)",
          warning: "var(--status-warning)",
          "warning-bg": "var(--status-warning-bg)",
          error: "var(--status-error)",
          "error-bg": "var(--status-error-bg)",
          info: "var(--status-info)",
          "info-bg": "var(--status-info-bg)",
        },
      },
      borderRadius: {
        card: "14px",
        control: "10px",
      },
      boxShadow: {
        washi: "0 1px 3px rgba(48, 40, 45, 0.04), 0 1px 2px rgba(48, 40, 45, 0.03)",
        "washi-md": "0 4px 12px rgba(48, 40, 45, 0.06)",
      },
    },
  },
  plugins: [],
};

export default config;
