import type { Metadata } from "next";
import { JetBrains_Mono, Newsreader, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";

import { AppShell } from "@/components/layout/AppShell";
import { loadSyncMeta } from "@/lib/data";

const jakartaSans = Plus_Jakarta_Sans({
  variable: "--font-sans",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

const newsreaderSerif = Newsreader({
  variable: "--font-serif",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

const jetbrainsMono = JetBrains_Mono({
  variable: "--font-mono",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

export const metadata: Metadata = {
  title: "TalentPulse — Job Market Observatory & Compensation Research",
  description:
    "Live ATS job market analytics, company-grouped compensation benchmarks, skill constellation, hiring velocity, and privacy-first resume matcher.",
};

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const syncMeta = await loadSyncMeta();

  return (
    <html
      lang="en"
      className={`${jakartaSans.variable} ${newsreaderSerif.variable} ${jetbrainsMono.variable} h-full antialiased`}
      suppressHydrationWarning
    >
      <body className="min-h-full bg-background text-foreground selection:bg-primary/15 selection:text-foreground">
        <AppShell syncMeta={syncMeta}>{children}</AppShell>
      </body>
    </html>
  );
}
