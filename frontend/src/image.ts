/**
 * Shrinks a photo before upload: at most 2000 px on the long side, saved as JPEG.
 * A phone photo of a receipt goes from 3-5 MB to about 300 KB and still reads well.
 * PDFs and small images are sent as they are.
 */
export async function shrinkImage(file: File, maxSide = 2000, quality = 0.85): Promise<{ blob: Blob; name: string }> {
  if (!file.type.startsWith("image/") || file.type === "image/gif") return { blob: file, name: file.name };
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
    const native = ["image/jpeg", "image/png", "image/webp"].includes(file.type);
    if (scale === 1 && file.size < 1_500_000 && native) return { blob: file, name: file.name };
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, "image/jpeg", quality));
    if (!blob) return { blob: file, name: file.name };
    return { blob, name: file.name.replace(/\.[^.]+$/, "") + ".jpg" };
  } catch {
    return { blob: file, name: file.name }; // the browser can't decode it: let the server decide
  }
}
