import { api } from "./api";

const LONGEST = 2400;

/** A phone's photo made smaller, as a JPEG without its location. Anything that can't be drawn is sent as it is. */
async function shrink(file: File): Promise<Blob> {
  if (file.type === "application/pdf" || typeof createImageBitmap !== "function") return file;
  try {
    const img = await createImageBitmap(file, { imageOrientation: "from-image" });
    const f = Math.min(1, LONGEST / Math.max(img.width, img.height));
    const c = document.createElement("canvas");
    c.width = Math.round(img.width * f);
    c.height = Math.round(img.height * f);
    const g = c.getContext("2d");
    if (!g) return file;
    g.fillStyle = "#fff"; // a transparent picture would turn black
    g.fillRect(0, 0, c.width, c.height);
    g.drawImage(img, 0, 0, c.width, c.height);
    img.close();
    return (await new Promise<Blob | null>((done) => c.toBlob(done, "image/jpeg", 0.88))) ?? file;
  } catch {
    return file;
  }
}

/** Sends a picture or PDF as the request body. The server checks what it really is. */
export async function upload<T>(path: string, file: File, method: "PUT" | "POST" = "PUT"): Promise<T> {
  const body = await shrink(file);
  return api<T>(path, { method, body, headers: { "Content-Type": body.type || "application/octet-stream" } });
}

export const PICTURES = "image/jpeg,image/png,image/webp";
export const PICTURES_AND_PDF = `application/pdf,${PICTURES}`;
