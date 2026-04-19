"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useDropzone } from "react-dropzone";
import { FileUp, Loader2 } from "lucide-react";
import { toast } from "sonner";

import { uploadStatement } from "@/lib/api";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

const MOCK_USER_ID = "123e4567-e89b-12d3-a456-426614174000";

const ACCEPTED_MIME_TYPES = {
  "text/csv": [".csv"],
  "application/vnd.ms-excel": [".xls"],
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"],
};

export function FileUploader() {
  const router = useRouter();
  const [isUploading, setIsUploading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const onDrop = async (acceptedFiles: File[]) => {
    const selected = acceptedFiles[0];
    if (!selected) {
      return;
    }

    setIsUploading(true);
    setErrorMessage(null);

    try {
      const result = await uploadStatement(selected, MOCK_USER_ID);
      toast.success("Готово! Анализ завершен.");
      router.push(`/analysis/${result.report_id}`);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Произошла неизвестная ошибка";
      setErrorMessage(message);
      toast.error(message);
    } finally {
      setIsUploading(false);
    }
  };

  const { getRootProps, getInputProps, isDragActive, open } = useDropzone({
    onDrop,
    maxFiles: 1,
    multiple: false,
    accept: ACCEPTED_MIME_TYPES,
    disabled: isUploading,
    noClick: true,
    noKeyboard: true,
  });

  const dropzoneClassName = useMemo(
    () =>
      [
        "group relative flex min-h-56 w-full cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors",
        isDragActive ? "border-primary bg-sky-100/80" : "border-sky-300 bg-white hover:bg-sky-50",
        isUploading ? "cursor-wait opacity-80" : "",
      ].join(" "),
    [isDragActive, isUploading],
  );

  return (
    <section className="space-y-4">
      <div {...getRootProps({ className: dropzoneClassName })}>
        <input {...getInputProps()} />
        {isUploading ? (
          <>
            <Loader2 className="mb-3 size-7 animate-spin text-primary" />
            <p className="text-base font-medium text-slate-700">Анализируем данные, пишем историю...</p>
          </>
        ) : (
          <>
            <FileUp className="mb-3 size-8 text-primary" />
            <p className="max-w-xl text-base leading-7 text-slate-700">
              Перетащи выписку сюда или нажми, чтобы выбрать файл (до 5000 строк)
            </p>
            <Button
              type="button"
              className="mt-6 bg-primary text-primary-foreground hover:bg-sky-600"
              onClick={(event) => {
                event.stopPropagation();
                open();
              }}
            >
              Выбрать файл
            </Button>
          </>
        )}
      </div>

      {errorMessage ? (
        <Alert variant="destructive">
          <AlertTitle>Не удалось загрузить выписку</AlertTitle>
          <AlertDescription>{errorMessage}</AlertDescription>
        </Alert>
      ) : null}
    </section>
  );
}