/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#0A0A0C",
        surface: "#121216",
        elevated: "#1A1A20",
        border: "#2A2A34",
        spotify: {
          DEFAULT: "#1DB954",
          bright: "#1ED760",
          ink: "#05210F",
        },
      },
    },
  },
  plugins: [],
};
