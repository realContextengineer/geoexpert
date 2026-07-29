import { writeFile } from "node:fs/promises";

const url = process.env.SUPABASE_URL;
const key = process.env.SUPABASE_PUBLISHABLE_KEY;

if (!url || !key) {
  throw new Error("SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY are required for the Studio build.");
}
if (!url.startsWith("https://") || !key.startsWith("sb_publishable_")) {
  throw new Error("Studio Supabase build variables have an unexpected format.");
}

const source = `// Generated at build time. The publishable key is protected by Supabase RLS.
export const SUPABASE_URL = ${JSON.stringify(url)};
export const SUPABASE_PUBLISHABLE_KEY = ${JSON.stringify(key)};
`;
await writeFile(new URL("../studio/config.js", import.meta.url), source, { encoding: "utf8", mode: 0o600 });
