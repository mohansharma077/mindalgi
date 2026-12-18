import type { Metadata } from "next";
import { Inter, Instrument_Serif } from "next/font/google";
import Shell from "@/components/Shell";
import "./globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });
const serif = Instrument_Serif({ subsets: ["latin"], weight: "400", style: ["normal", "italic"], variable: "--font-serif" });

const DESCRIPTION = "Turn one idea into finished short-form videos. Mindalgi writes, illustrates, voices and captions videos, cuts long recordings into clips, runs story series and publishes to TikTok after you approve.";

export const metadata: Metadata = {
  metadataBase: new URL("https://mindalgi.studio"),
  title: "Mindalgi — AI Creator Studio",
  description: DESCRIPTION,
  alternates: { canonical: "/" },
  openGraph: {
    type: "website", siteName: "Mindalgi", url: "/", title: "Mindalgi — From one idea to endless content", description: DESCRIPTION,
    images: [{ url: "/home/og.jpg", width: 1200, height: 630, alt: "Videos made with Mindalgi" }],
  },
  twitter: { card: "summary_large_image", title: "Mindalgi — From one idea to endless content", description: DESCRIPTION, images: ["/home/og.jpg"] },
};

// Runs before first paint: a signed-in hint hides the public homepage so the studio opens without a flash.
const AUTH_HINT = "try{if(localStorage.getItem('vm_signed_in'))document.documentElement.classList.add('vm-auth')}catch(e){}";

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${serif.variable}`} suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: AUTH_HINT }} /></head>
      <body className="font-sans antialiased">
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
