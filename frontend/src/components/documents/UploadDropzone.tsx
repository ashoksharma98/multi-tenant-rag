import { useRef, useState, type DragEvent } from "react";
import { Upload } from "lucide-react";
import { ACCEPTED_DOCUMENT_TYPES, MAX_UPLOAD_SIZE_BYTES } from "@/api/documents";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { formatBytes } from "@/lib/format";

interface UploadDropzoneProps {
  onFile: (file: File) => void;
  onReject: (message: string) => void;
  uploading: boolean;
}

/** Returns an error message if the file can't be uploaded, otherwise null. */
export function validateFile(file: File): string | null {
  const lower = file.name.toLowerCase();
  if (!ACCEPTED_DOCUMENT_TYPES.some((ext) => lower.endsWith(ext))) {
    return `"${file.name}" isn't supported. Upload a ${ACCEPTED_DOCUMENT_TYPES.join(", ")} file.`;
  }
  if (file.size === 0) return `"${file.name}" is empty.`;
  if (file.size > MAX_UPLOAD_SIZE_BYTES) {
    return `"${file.name}" is too large. The limit is ${formatBytes(MAX_UPLOAD_SIZE_BYTES)}.`;
  }
  return null;
}

export function UploadDropzone({ onFile, onReject, uploading }: UploadDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  function handleFiles(files: FileList | null) {
    const file = files?.[0];
    if (!file) return;
    const problem = validateFile(file);
    if (problem) onReject(problem);
    else onFile(file);
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragging(false);
    if (!uploading) handleFiles(e.dataTransfer.files);
  }

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      className={cn(
        "relative flex flex-wrap items-center justify-between gap-4 overflow-hidden rounded-xl border border-dashed px-5 py-6 transition-colors duration-200",
        dragging ? "border-ink bg-wash" : "border-line-strong"
      )}
    >
      <div aria-live="polite">
        <p className="font-medium text-ink">
          {uploading ? "Uploading…" : dragging ? "Drop to upload" : "Drop a file here"}
        </p>
        <p className="mt-0.5 text-ink-soft">PDF, text or Markdown, up to {formatBytes(MAX_UPLOAD_SIZE_BYTES)}</p>
      </div>
      <Button variant="secondary" disabled={uploading} onClick={() => inputRef.current?.click()}>
        <Upload className="size-4" aria-hidden /> Choose a file
      </Button>
      {uploading && (
        <div className="absolute inset-x-0 bottom-0 h-0.5 animate-fade-in bg-line" aria-hidden>
          <div className="h-full w-1/3 animate-slide bg-ink" />
        </div>
      )}
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED_DOCUMENT_TYPES.join(",")}
        className="sr-only"
        tabIndex={-1}
        aria-label="Upload a document"
        onChange={(e) => {
          handleFiles(e.target.files);
          e.target.value = ""; // allow re-selecting the same file
        }}
      />
    </div>
  );
}
