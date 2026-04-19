type AnalysisPageProps = {
  params: Promise<{ report_id: string }>;
};

export default async function AnalysisPage({ params }: AnalysisPageProps) {
  const { report_id } = await params;

  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col px-6 py-12 sm:px-10">
      <h1 className="text-2xl font-semibold text-slate-900">Отчет создан</h1>
      <p className="mt-3 text-slate-600">ID отчета: {report_id}</p>
      <p className="mt-6 text-slate-600">
        Здесь появится детальная страница анализа с историей, рекомендациями и планом.
      </p>
    </main>
  );
}