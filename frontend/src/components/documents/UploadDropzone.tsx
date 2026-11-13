import { useRef, useState, type DragEvent } from "react";
import { UploadCloud } from "lucide-react";
import { ACCEPTED_DOCUMENT_TYPES, MAX_UPLOAD_SIZE_BYTES } from "@/api/documents";
import { Spinner } from "@/components/ui/Spinner";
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
        "flex flex-col items-center gap-2 rounded-lg border-2 border-dashed px-6 py-8 text-center transition-colors",
        dragging ? "border-brand-400 bg-brand-50" : "border-slate-300 bg-white"
      )}
    >
      {uploading ? <Spinner className="size-6" /> : <UploadCloud className="size-6 text-slate-400" aria-hidden />}
      <p className="text-sm text-slate-700">
        {uploading ? (
          "Uploading…"
        ) : (
          <>
            Drag a file here, or{" "}
            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              className="font-medium text-brand-600 hover:underline"
            >
              browse
            </button>
          </>
        )}
      </p>
      <p className="text-xs text-slate-500">
        {ACCEPTED_DOCUMENT_TYPES.join(", ")} · up to {formatBytes(MAX_UPLOAD_SIZE_BYTES)}
      </p>
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED_DOCUMENT_TYPES.join(",")}
        className="sr-only"
        aria-label="Upload a document"
        onChange={(e) => {
          handleFiles(e.target.files);
          e.target.value = ""; // allow re-selecting the same file
        }}
      />
    </div>
  );
}
