import os
import io
import json
import csv
import time
import vertexai
from dotenv import load_dotenv
from google.cloud import documentai_v1 as documentai
from google.cloud import storage
from vertexai.generative_models import GenerativeModel

load_dotenv(dotenv_path="../.env")

PROJECT_ID     = os.getenv("GCP_PROJECT_ID")
GCP_LOCATION   = os.getenv("GCP_LOCATION",   "us-central1")
PROCESSOR_ID   = os.getenv("DOCAI_PROCESSOR_ID")
DOCAI_LOCATION = os.getenv("DOCAI_LOCATION",  "us")
GCS_BUCKET     = os.getenv("GCS_BUCKET")
POLL_INTERVAL  = 10   # seconds between status checks


# ── A: Upload PDF to GCS ──────────────────────────────────────────────────────

def upload_to_gcs(pdf_path: str) -> str:
    """Upload local PDF to GCS and return its gs:// URI."""
    filename   = os.path.basename(pdf_path)
    gcs_path   = f"input/{filename}"
    client     = storage.Client()
    bucket     = client.bucket(GCS_BUCKET)
    blob       = bucket.blob(gcs_path)

    print(f"  → Uploading to gs://{GCS_BUCKET}/{gcs_path} ...")
    blob.upload_from_filename(pdf_path, content_type="application/pdf")
    print(f"  → Upload complete")
    return f"gs://{GCS_BUCKET}/{gcs_path}"


# ── B: Submit Async Batch Job to Document AI ──────────────────────────────────

def submit_batch_job(gcs_input_uri: str, filename: str) -> str:
    """Submit a batch processing job. Returns the GCS output folder URI."""
    client     = documentai.DocumentProcessorServiceClient()
    name       = (
        f"projects/{PROJECT_ID}/locations/{DOCAI_LOCATION}"
        f"/processors/{PROCESSOR_ID}"
    )
    gcs_output_uri = f"gs://{GCS_BUCKET}/output/{filename}/"

    input_config = documentai.BatchDocumentsInputConfig(
        gcs_documents=documentai.GcsDocuments(
            documents=[
                documentai.GcsDocument(
                    gcs_uri=gcs_input_uri,
                    mime_type="application/pdf"
                )
            ]
        )
    )
    output_config = documentai.DocumentOutputConfig(
        gcs_output_config=documentai.DocumentOutputConfig.GcsOutputConfig(
            gcs_uri=gcs_output_uri
        )
    )

    request = documentai.BatchProcessRequest(
        name=name,
        input_documents=input_config,
        document_output_config=output_config,
    )

    print(f"  → Submitting batch job...")
    operation = client.batch_process_documents(request=request)
    print(f"  → Job submitted: {operation.operation.name}")
    return operation, gcs_output_uri


# ── C: Poll Until Job Completes ───────────────────────────────────────────────

def wait_for_job(operation) -> None:
    """Poll the long-running operation until it finishes."""
    print(f"  → Waiting for Document AI to finish", end="", flush=True)
    while not operation.done():
        time.sleep(POLL_INTERVAL)
        print(".", end="", flush=True)
    print(" Done!")

    if operation.cancelled():
        raise RuntimeError("Batch job was cancelled.")
    if operation.exception():
        raise RuntimeError(f"Batch job failed: {operation.exception()}")


# ── D: Fetch Extracted Text from GCS Output ───────────────────────────────────

def fetch_text_from_gcs(gcs_output_uri: str) -> str:
    """Read Document AI JSON output files from GCS and extract text."""
    client     = storage.Client()
    # Strip gs://bucket/ prefix to get folder path
    prefix     = gcs_output_uri.replace(f"gs://{GCS_BUCKET}/", "")
    blobs      = list(client.list_blobs(GCS_BUCKET, prefix=prefix))

    if not blobs:
        raise FileNotFoundError(
            f"No output files found at {gcs_output_uri}. "
            "Job may still be running or failed silently."
        )

    all_text = []
    print(f"  → Reading {len(blobs)} output file(s) from GCS...")
    for blob in blobs:
        if not blob.name.endswith(".json"):
            continue
        raw     = blob.download_as_text()
        doc     = json.loads(raw)
        # Document AI output stores text in doc["text"]
        text    = doc.get("text", "")
        all_text.append(text)

    full_text = "\n".join(all_text)
    print(f"  → Extracted {len(full_text):,} characters total")
    return full_text


# ── E: Infer Schema via Vertex AI Gemini ─────────────────────────────────────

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
        generation_config={"temperature": 0.1, "max_output_tokens": 8192}
    )
    raw = response.text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return json.loads(raw.strip())


# ── F: Convert to CSV ─────────────────────────────────────────────────────────

HEADERS = [
    "source_file", "table_name", "table_description",
    "column_name", "column_description", "datatype",
    "nullable", "is_pii", "phi_hipaa", "sample_values", "hl7_fhir_mapping"
]

def tables_to_csv(tables: list, source: str) -> str:
    buf = io.StringIO()
    w   = csv.DictWriter(buf, fieldnames=HEADERS, extrasaction="ignore")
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


# ── Main Pipeline ─────────────────────────────────────────────────────────────

def process_pdf(pdf_path: str, output_csv: str = None):
    filename = os.path.basename(pdf_path)
    print(f"\n📄 Processing: {filename}")

    print("\n[1/4] Uploading PDF to GCS...")
    gcs_input_uri = upload_to_gcs(pdf_path)

    print("\n[2/4] Running Document AI Batch Job (async)...")
    operation, gcs_output_uri = submit_batch_job(gcs_input_uri, filename)
    wait_for_job(operation)

    print("\n[3/4] Fetching extracted text from GCS...")
    text = fetch_text_from_gcs(gcs_output_uri)

    print("\n[4/4] Inferring schema with Gemini & building CSV...")
    tables     = infer_schema_with_gemini(text, filename)
    total_cols = sum(len(t.get("columns", [])) for t in tables)
    print(f"  → Found {len(tables)} table(s), {total_cols} columns")

    csv_content = tables_to_csv(tables, filename)
    if output_csv is None:
        output_csv = filename.replace(".pdf", "_data_dictionary.csv")

    with open(output_csv, "w", newline="") as f:
        f.write(csv_content)

    print(f"\n✅ Done! Saved to: {output_csv}")
    print(f"   Rows written: {csv_content.count(chr(10)) - 1}")
    return tables, csv_content

