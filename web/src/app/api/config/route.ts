import { BROWSER_MAX_FILES, BROWSER_MAX_FILE_BYTES } from "@/lib/github";

export async function GET() {
  return Response.json({
    hasServerKey: Boolean(process.env.GEMINI_API_KEY?.trim()),
    limits: {
      maxFiles: BROWSER_MAX_FILES,
      maxFileKb: Math.round(BROWSER_MAX_FILE_BYTES / 1024),
    },
  });
}
