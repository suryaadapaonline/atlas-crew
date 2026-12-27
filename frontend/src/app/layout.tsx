import type { Metadata } from "next";
import { Inter, Source_Serif_4 } from "next/font/google";
import Link from "next/link";
import "./globals.css";
import { ThemeToggle } from "@/components/theme-toggle";
import { AuthHeader } from "@/components/auth-header";

const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
  display: "swap",
});

const sourceSerif = Source_Serif_4({
  variable: "--font-source-serif",
  subsets: ["latin"],
  display: "swap",
});

export const metadata: Metadata = {
  title: "Atlas Crew AI",
  description: "A thoughtful travel plan, made with a team of AI specialists.",
};

const themeBootstrap = `(() => {
  try {
    const saved = localStorage.getItem("atlas-theme");
    const preference = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    document.documentElement.dataset.theme = saved === "light" || saved === "dark" ? saved : preference;
  } catch {
    document.documentElement.dataset.theme = "light";
  }
})();`;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html
      lang="en"
      data-theme="light"
      suppressHydrationWarning
      className={`${inter.variable} ${sourceSerif.variable}`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeBootstrap }} />
      </head>
      <body>
        <header className="mx-auto flex w-full max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-5 sm:px-6">
          <Link
            className="font-serif text-xl font-semibold tracking-tight text-brand-foreground"
            href="/"
          >
            Atlas Crew
          </Link>
          <div className="flex flex-wrap items-center justify-end gap-2 sm:gap-4">
            <AuthHeader />
            <ThemeToggle />
          </div>
        </header>
        {children}
      </body>
    </html>
  );
}
