// Fonts are served from files in this repo (app/fonts/, SIL Open Font License),
// not downloaded from Google during the build, so a build never needs the internet
// for fonts (BUG-009). Each file is a variable font covering all weights used.
import localFont from "next/font/local";

export const geistSans = localFont({
  src: "./fonts/Geist-Variable.woff2",
  variable: "--font-geist-sans",
  weight: "100 900",
  display: "swap",
});

export const geistMono = localFont({
  src: "./fonts/GeistMono-Variable.woff2",
  variable: "--font-geist-mono",
  weight: "100 900",
  display: "swap",
});

// Latin subset only, the same subset the pages used before.
export const jakarta = localFont({
  src: "./fonts/PlusJakartaSans-latin-Variable.woff2",
  weight: "200 800",
  display: "swap",
});
