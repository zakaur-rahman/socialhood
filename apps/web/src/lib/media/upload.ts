/**
 * Signed direct upload (TR-MED-01): ask the API for a signature, send the file straight to
 * Cloudinary (XMLHttpRequest, for the progress ring), then register the asset with the API.
 * The file never passes through our servers.
 */
import type { Api } from "@/lib/api/client";
import { unwrap } from "@/lib/api/queries/unwrap";
import type { AssetPurpose, MediaAsset, Platform, ResourceType, UploadSignature } from "@/lib/api/types";

const KB = 1024;
const MB = 1024 * KB;

type FileKind = "image" | "video" | "audio" | "file";
type Rule = { label: string; extensions: string[]; maxBytes: number };

// The extension decides the kind: browsers report no MIME type for many documents.
const KIND_BY_EXTENSION: Record<string, FileKind> = {
  jpg: "image",
  jpeg: "image",
  png: "image",
  webp: "image",
  heic: "image",
  mp4: "video",
  mov: "video",
  webm: "video",
  avi: "video",
  "3gp": "video",
  mp3: "audio",
  m4a: "audio",
  aac: "audio",
  wav: "audio",
  ogg: "audio",
  opus: "audio",
  amr: "audio",
  pdf: "file",
  txt: "file",
  doc: "file",
  docx: "file",
  xls: "file",
  xlsx: "file",
  ppt: "file",
  pptx: "file",
};

// Meta's documented limits (Instagram Messaging; WhatsApp Cloud API media), as the API enforces
// them. Images are converted to JPEG and video to MP4 when sent, so any stored format works.
const RULES: Record<Platform, Partial<Record<FileKind, Rule>>> = {
  instagram: {
    image: { label: "Images", extensions: ["jpg", "jpeg", "png", "webp", "heic"], maxBytes: 8 * MB },
    video: { label: "Videos", extensions: ["mp4", "mov", "webm", "avi"], maxBytes: 25 * MB },
    audio: { label: "Audio files", extensions: ["aac", "m4a", "wav"], maxBytes: 25 * MB },
    file: { label: "Files", extensions: ["pdf"], maxBytes: 25 * MB },
  },
  // Messenger takes attachments by URL up to 25 MB (unverified, GR-29); the API accepts any format
  // we store, so these are the ones the file picker offers.
  facebook: {
    image: { label: "Images", extensions: ["jpg", "jpeg", "png", "webp", "heic"], maxBytes: 25 * MB },
    video: { label: "Videos", extensions: ["mp4", "mov", "webm", "avi"], maxBytes: 25 * MB },
    audio: { label: "Audio files", extensions: ["aac", "m4a", "wav", "mp3", "ogg"], maxBytes: 25 * MB },
    file: {
      label: "Files",
      extensions: ["pdf", "txt", "doc", "docx", "xls", "xlsx", "ppt", "pptx"],
      maxBytes: 25 * MB,
    },
  },
  whatsapp: {
    image: { label: "Images", extensions: ["jpg", "jpeg", "png", "webp", "heic"], maxBytes: 5 * MB },
    video: { label: "Videos", extensions: ["mp4", "mov", "3gp"], maxBytes: 16 * MB },
    audio: { label: "Audio files", extensions: ["aac", "amr", "mp3", "m4a", "ogg", "opus"], maxBytes: 16 * MB },
    file: {
      label: "Files",
      extensions: ["pdf", "txt", "doc", "docx", "xls", "xlsx", "ppt", "pptx"],
      maxBytes: 100 * MB,
    },
  },
  // The website chat takes text only (GR-28, C-111: no attachments).
  web: {},
  // YouTube has no DMs; its videos are uploaded from the composer, not attached to a message.
  youtube: {},
  // Telegram fetches the file by its address (C-239): photos up to 5 MB, the rest 20 MB, and as a
  // document only PDF.
  telegram: {
    image: { label: "Images", extensions: ["jpg", "jpeg", "png", "webp", "heic"], maxBytes: 5 * MB },
    video: { label: "Videos", extensions: ["mp4", "mov", "webm", "avi"], maxBytes: 20 * MB },
    audio: { label: "Audio files", extensions: ["mp3", "m4a"], maxBytes: 20 * MB },
    file: { label: "Files", extensions: ["pdf"], maxBytes: 20 * MB },
  },
};

const PLATFORM_NAME: Record<Platform, string> = {
  instagram: "Instagram",
  whatsapp: "WhatsApp",
  facebook: "Facebook",
  web: "Website chat",
  youtube: "YouTube",
  telegram: "Telegram",
};

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : "";
}

function kindOf(file: Pick<File, "name" | "type">): FileKind | null {
  const byName = KIND_BY_EXTENSION[extensionOf(file.name)];
  if (byName) return byName;
  if (file.type.startsWith("image/")) return "image";
  if (file.type.startsWith("video/")) return "video";
  if (file.type.startsWith("audio/")) return "audio";
  return null;
}

function formatSize(bytes: number): string {
  return bytes >= MB ? `${bytes / MB} MB` : `${bytes / KB} KB`;
}

/** Cloudinary's resource type: audio is stored as "video", documents as "raw". */
export function resourceTypeFor(file: Pick<File, "name" | "type">): ResourceType {
  const kind = kindOf(file);
  if (kind === "image") return "image";
  if (kind === "video" || kind === "audio") return "video";
  return "raw";
}

function checkFor(platform: Platform) {
  return (file: File): string | null => {
    const name = PLATFORM_NAME[platform];
    const kind = kindOf(file);
    const rule = kind ? RULES[platform][kind] : undefined;
    if (!rule || !rule.extensions.includes(extensionOf(file.name) || "")) {
      return `${name} can't send this type of file.`;
    }
    if (file.size > rule.maxBytes) return `${rule.label} can be up to ${formatSize(rule.maxBytes)} on ${name}.`;
    return null;
  };
}

function acceptFor(platform: Platform): string {
  return Object.values(RULES[platform])
    .flatMap((rule) => rule.extensions.map((extension) => `.${extension}`))
    .join(",");
}

/** What each platform accepts in a DM (FR-INB-08), for the file picker and a quick check. */
export const ATTACHMENT_RULES: Record<Platform, { accept: string; check: (file: File) => string | null }> = {
  instagram: { accept: acceptFor("instagram"), check: checkFor("instagram") },
  whatsapp: { accept: acceptFor("whatsapp"), check: checkFor("whatsapp") },
  facebook: { accept: acceptFor("facebook"), check: checkFor("facebook") },
  web: { accept: acceptFor("web"), check: checkFor("web") },
  youtube: { accept: acceptFor("youtube"), check: checkFor("youtube") },
  telegram: { accept: acceptFor("telegram"), check: checkFor("telegram") },
};

/** WhatsApp stickers: 512 x 512 WebP up to 500 KB (the API checks the size in pixels). */
export const STICKER_RULE = {
  accept: ".webp",
  check(file: File): string | null {
    if (extensionOf(file.name) !== "webp") return "Stickers are WebP images.";
    if (file.size > 500 * KB) return "Stickers can be up to 500 KB.";
    return null;
  },
};

export class UploadError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UploadError";
  }
}

type UploadOptions = {
  onProgress?: (fraction: number) => void;
  signal?: AbortSignal;
};

/**
 * Cloudinary takes a single upload request up to 100 MB (its free plan's limit too); a larger
 * file, such as a Reel (Instagram allows up to 300 MB), goes in chunks of this size, each with a
 * Content-Range, tied together by one X-Unique-Upload-Id (C-134). Needs a plan that allows files
 * of that size; the API's ``post_video_max_mb`` setting decides what is accepted at all.
 */
export const SINGLE_UPLOAD_MAX_BYTES = 100 * MB;
export const CHUNK_BYTES = 20 * MB;

/** The byte ranges a large file is sent in. */
export function chunkRanges(size: number, chunk = CHUNK_BYTES): { start: number; end: number }[] {
  const ranges: { start: number; end: number }[] = [];
  for (let start = 0; start < size; start += chunk) ranges.push({ start, end: Math.min(start + chunk, size) - 1 });
  return ranges;
}

/** POST the file to Cloudinary with the signed parameters; resolves with its public_id. */
export async function sendToStorage(
  signature: UploadSignature & { tags?: string; public_id?: string | null },
  file: File,
  options: UploadOptions = {},
): Promise<{ public_id: string }> {
  if (file.size <= SINGLE_UPLOAD_MAX_BYTES) return sendPart(signature, file, options);
  const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`;
  let last: { public_id: string } | null = null;
  for (const { start, end } of chunkRanges(file.size)) {
    last = await sendPart(signature, file.slice(start, end + 1), {
      ...options,
      onProgress: (fraction) => options.onProgress?.((start + fraction * (end + 1 - start)) / file.size),
      headers: { "X-Unique-Upload-Id": id, "Content-Range": `bytes ${start}-${end}/${file.size}` },
      name: file.name,
    });
  }
  if (!last?.public_id) throw new UploadError("The upload didn't finish. Try again.");
  return last;
}

function sendPart(
  signature: UploadSignature & { tags?: string; public_id?: string | null },
  file: Blob,
  { onProgress, signal, headers, name }: UploadOptions & { headers?: Record<string, string>; name?: string } = {},
): Promise<{ public_id: string }> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    if (name) form.append("file", file, name);
    else form.append("file", file);
    form.append("api_key", signature.api_key);
    form.append("timestamp", String(signature.timestamp));
    form.append("folder", signature.folder);
    // An AI app's upload ticket (C-165) is signed with a tag.
    if (signature.tags) form.append("tags", signature.tags);
    if (signature.public_id) form.append("public_id", signature.public_id);
    if (signature.allowed_formats) form.append("allowed_formats", signature.allowed_formats);
    form.append("signature", signature.signature);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", signature.upload_url);
    for (const [key, value] of Object.entries(headers ?? {})) xhr.setRequestHeader(key, value);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress?.(event.loaded / event.total);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const body = JSON.parse(xhr.responseText) as { public_id?: string };
          if (body.public_id) return resolve({ public_id: body.public_id });
        } catch {
          // fall through
        }
        // A chunk before the last is acknowledged without the finished file.
        if (headers) return resolve({ public_id: "" });
      }
      reject(new UploadError("The upload didn't finish. Try again."));
    };
    xhr.onerror = () => reject(new UploadError("The upload didn't finish. Check your connection and try again."));
    xhr.onabort = () => reject(new DOMException("Upload cancelled", "AbortError"));
    signal?.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(form);
  });
}

type AssetOptions = UploadOptions & {
  /** What the file is for: a message attachment (default) or a knowledge file (F-14). */
  purpose?: AssetPurpose;
  /** Overrides the type from the extension; knowledge files are always "raw". */
  resourceType?: ResourceType;
};

/** The whole flow for one file: signature, direct upload, registration. */
export async function uploadAsset(api: Api, wid: string, file: File, options: AssetOptions = {}): Promise<MediaAsset> {
  const resource_type = options.resourceType ?? resourceTypeFor(file);
  const signature = await unwrap(
    api.POST("/v1/w/{wid}/media-assets/upload-signature", {
      params: { path: { wid } },
      body: { resource_type, purpose: options.purpose ?? "message", extension: extensionOf(file.name) || undefined },
    }),
  );
  const { public_id } = await sendToStorage(signature, file, options);
  return unwrap(api.POST("/v1/w/{wid}/media-assets", { params: { path: { wid } }, body: { public_id, resource_type } }));
}

// ---- knowledge files (FR-KB-01): PDF, DOCX, TXT, MD up to 10 MB, stored as raw

export const KNOWLEDGE_FILE_RULE = {
  accept: ".pdf,.docx,.txt,.md",
  maxBytes: 10 * MB,
  check(file: File): string | null {
    if (!["pdf", "docx", "txt", "md"].includes(extensionOf(file.name))) return "Use a PDF, DOCX, TXT or MD file.";
    if (file.size > 10 * MB) return "Files can be up to 10 MB.";
    return null;
  },
};
