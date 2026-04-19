import Link from "next/link";

import { FileUploader } from "@/components/FileUploader";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col justify-center px-6 py-12 sm:px-10 sm:py-16">
      <Card className="border-sky-200/80 bg-white/90 shadow-xl shadow-sky-100/60 backdrop-blur">
        <CardHeader className="space-y-4">
          <CardTitle className="text-3xl leading-tight font-semibold sm:text-5xl">
            <span className="bg-gradient-to-r from-primary via-sky-400 to-accent bg-clip-text text-transparent">
              Твои расходы рассказывают историю. Давай ее прочитаем.
            </span>
          </CardTitle>
          <p className="max-w-3xl text-base leading-7 text-slate-600 sm:text-lg">
            Загрузи выписку из банка (CSV/Excel). AI проанализирует ее, найдет скрытые тренды и
            напишет понятный рассказ о твоих финансах без скучных таблиц.
          </p>
          <Link
            href="/sample.csv"
            className="inline-flex w-fit items-center rounded-md border border-sky-300 bg-sky-100 px-4 py-2 text-sm font-medium text-sky-900 transition-colors hover:bg-sky-200"
          >
            Скачать пример выписки
          </Link>
        </CardHeader>
        <CardContent>
          <FileUploader />
        </CardContent>
      </Card>
    </main>
  );
}
