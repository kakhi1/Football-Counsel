/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      // Colours come from the CSS variables in src/index.css, so one class works in both themes.
      colors: {
        canvas: 'var(--bg)',
        surface: 'var(--surface)',
        raised: 'var(--surface2)',
        line: 'var(--line)',
        ink: 'var(--text)',
        muted: 'var(--muted)',
        accent: 'var(--accent)',
        'accent-ink': 'var(--accent-ink)',
        'accent-soft': 'var(--accent-soft)',
        pro: 'var(--amber)',
        'pro-ink': 'var(--amber-ink)',
        'pro-soft': 'var(--amber-soft)',
        info: 'var(--sky)',
        'info-soft': 'var(--sky-soft)',
        danger: 'var(--danger)',
      },
      fontFamily: {
        display: ['"Space Grotesk"', 'Inter', '-apple-system', 'sans-serif'],
        sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'monospace'],
      }
    },
  },
  plugins: [],
}
