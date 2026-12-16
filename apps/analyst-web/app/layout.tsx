import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "BANTAY | Synthetic Engineering Environment",
  description:
    "Synthetic-only BANTAY engineering demonstrator. Not connected to operational sources.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
