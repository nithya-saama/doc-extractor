import os
import json
import csv
import io
import vertexai
from dotenv import load_dotenv
from google.cloud import documentai_v1 as documentai
from vertexai.generative_models import GenerativeModel

load_dotenv(dotenv_path="../.env")

PROJECT_ID     = os.getenv("GCP_PROJECT_ID")
GCP_LOCATION   = os.getenv("GCP_LOCATION", "us-central1")
PROCESSOR_ID   = os.getenv("DOCAI_PROCESSOR_ID")
DOCAI_LOCATION = os.getenv("DOCAI_LOCATION", "us")


# ── A: Extract text from PDF via Document AI ──────────────────────────────────

def extract_text_from_pdf(pdf_path: str) -> str:
    client = documentai.DocumentProcessorServiceClient()
    processor_name = (
        f"projects/{PROJECT_ID}/locations/{DOCAI_LOCATION}"
        f"/processors/{PROCESSOR_ID}"
    )
    with open(pdf_path, "rb") as f:
        pdf_bytes = f.read()

    request = documentai.ProcessRequest(
        name=processor_name,
        raw_document=documentai.RawDocument(
            content=pdf_bytes,
            mime_type="application/pdf"
        )
    )
    print("  → Sending to Document AI...")
    result = client.process_document(request=request)
    text = result.document.text
    print(f"  → Extracted {len(text)} characters")
    return text


# ── B: Infer schema via Vertex AI Gemini ──────────────────────────────────────

PROMPT = """
You are a healthcare data expert. Analyze this PDF text and return a data dictionary.

Return ONLY a JSON array. No explanation, no markdown.

Format:
[
  {{
    "table_name": "string",
    "table_description": "string",
    "columns": [
      {{
        "column_name": "string",
        "column_description": "string",
        "datatype": "string",
        "nullable": "Yes or No",
        "is_pii": "Yes or No",
        "phi_hipaa": "Yes or No",
        "sample_values": "string",
        "hl7_fhir_mapping": "string or N/A"
      }}
    ]
  }}
]

PDF filename: {filename}
Extracted text:
{text}
"""

def infer_schema_with_gemini(text: str, filename: str) -> list:
    vertexai.init(project=PROJECT_ID, location=GCP_LOCATION)
    model = GenerativeModel("gemini-2.5-pro")
    print("  → Calling Gemini...")
    response = model.generate_content(
        PROMPT.format(filename=filename, text=text[:6000]),
        generation_config={"temperature": 0.1, "max_output_tokens": 9000}
    )
    raw = response.text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return json.loads(raw.strip())


# ── C: Convert to CSV ─────────────────────────────────────────────────────────

HEADERS = [
    "source_file", "table_name", "table_description",
    "column_name", "column_description", "datatype",
    "nullable", "is_pii", "phi_hipaa", "sample_values", "hl7_fhir_mapping"
]

def tables_to_csv(tables: list, source: str) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=HEADERS, extrasaction="ignore")
    w.writeheader()
    for t in tables:
        for col in t.get("columns", []):
            w.writerow({
                "source_file":       source,
                "table_name":        t.get("table_name", ""),
                "table_description": t.get("table_description", ""),
                **col
            })
    return buf.getvalue()


# ── Main pipeline ─────────────────────────────────────────────────────────────

def process_pdf(pdf_path: str, output_csv: str = None):
    filename = os.path.basename(pdf_path)
    print(f"\n📄 Processing: {filename}")

    print("\n[1/3] Extracting text with Document AI...")
    text = extract_text_from_pdf(pdf_path)

    print("\n[2/3] Inferring schema with Gemini...")
    tables = infer_schema_with_gemini(text, filename)
    total_cols = sum(len(t.get("columns", [])) for t in tables)
    print(f"  → Found {len(tables)} table(s), {total_cols} columns")

    print("\n[3/3] Building CSV...")
    csv_content = tables_to_csv(tables, filename)

    if output_csv is None:
        output_csv = filename.replace(".pdf", "_data_dictionary.csv")

    with open(output_csv, "w", newline="") as f:
        f.write(csv_content)

    print(f"\n✅ Done! Saved to: {output_csv}")
    print(f"   Rows written: {csv_content.count(chr(10)) - 1}")
    return tables, csv_content

