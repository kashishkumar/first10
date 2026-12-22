import type { Metadata } from "next";
import "./globals.css";

const apiOrigin = process.env.NEXT_PUBLIC_API_URL ?? "";

export const metadata: Metadata = {
  title: "First10 · Customer discovery",
  description: "Find people already describing the problem you solve. Compare customer groups and read their original posts.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      {apiOrigin && (
        <head>
          <link rel="preconnect" href={apiOrigin} crossOrigin="anonymous" />
        </head>
      )}
      <body>{children}</body>
    </html>
  );
}
