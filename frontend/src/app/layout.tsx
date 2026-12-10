import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "SquatTracker — AI Squat Standards Coach",
  description:
    "Side-view barbell squat movement annotation and document-grounded form assessment.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
