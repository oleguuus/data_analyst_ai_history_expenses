const API_BASE_URL = "http://localhost:8000";

export type AnalyzeResponse = {
  report_id: string;
  status: string;
  metrics_json: Record<string, unknown>;
  story_text: string;
  recommendations_json: string[];
};

export async function uploadStatement(file: File, userId: string): Promise<AnalyzeResponse> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("user_id", userId);

  const response = await fetch(`${API_BASE_URL}/api/v1/reports/analyze`, {
    method: "POST",
    body: formData,
  });

  const data = (await response.json().catch(() => ({}))) as {
    detail?: string;
  } & Partial<AnalyzeResponse>;

  if (!response.ok) {
    const fallbackMessage = "Не удалось обработать файл. Попробуйте снова.";
    throw new Error(data.detail || fallbackMessage);
  }

  return data as AnalyzeResponse;
}