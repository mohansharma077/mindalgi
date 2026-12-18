import type { MetadataRoute } from "next";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: { userAgent: "*", allow: ["/", "/pricing", "/terms", "/privacy", "/signup", "/login"], disallow: ["/api/", "/admin", "/settings"] },
    sitemap: "https://mindalgi.studio/sitemap.xml",
  };
}
