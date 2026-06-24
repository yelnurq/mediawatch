import type { Metadata } from "next";
import "./globals.css";
import "reactflow/dist/style.css";
import { AuthGate } from "@/components/auth-gate";

export const metadata: Metadata = {
  title: "AI Media Watch — Financial Crime Intelligence",
  description:
    "AI-powered Fraud, Gambling & Scam Investigation Platform. Analyze social media videos and automatically create investigation cases.",
  icons: { icon: "/favicon.svg" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-bg text-slate-200 antialiased">
        <AuthGate>{children}</AuthGate>
      </body>
    </html>
  );
}
