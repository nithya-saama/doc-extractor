# 🏥 Healthcare PDF → Data Dictionary Extractor
> Document AI (Batch OCR) + Vertex AI Gemini → CSV

Extracts a structured data dictionary from any healthcare PDF. Runs in **Cloud Shell**.

---

## Stack
| Service | Role |
|---|---|
| **Cloud Storage** | Input PDF + Document AI output |
| **Document AI OCR** (Batch) | Full-PDF text extraction, no page limit |
| **Vertex AI Gemini 2.5 Pro** | Per-table schema + PHI/FHIR inference |

---

## Prerequisites
- GCP project with billing enabled
- APIs: `documentai.googleapis.com`, `aiplatform.googleapis.com`, `storage.googleapis.com`
- A GCS bucket
- Document AI **OCR_PROCESSOR** in region `us`

---

## Quick Setup (Cloud Shell)

```bash
# Enable APIs
gcloud services enable documentai.googleapis.com aiplatform.googleapis.com storage.googleapis.com

# Create Document AI processor — copy the Processor ID from output
gcloud documentai processors create \
  --display-name="hprocessor_name" \
  --type="OCR_PROCESSOR" \
  --location="us"

# Configure .env
cat > .env << EOF
GCP_PROJECT_ID=your-project-id
DOCAI_PROCESSOR_ID=your-processor-id
DOCAI_LOCATION=us
GCP_LOCATION=us-central1
GCS_BUCKET=your-bucket-name
EOF

# Install dependencies
pip install google-cloud-documentai google-cloud-aiplatform \
            vertexai python-dotenv google-cloud-storage -q
```

---

## Run

```bash
python3 test.py
```

Update `PDF_FILE` in `test.py` to point to your PDF. Upload via Cloud Shell **⋮ → Upload** or `gsutil cp`.

---

## Output CSV Schema

| Column | Description |
|---|---|
| `source_file` | Input filename |
| `table_name` | Entity/table name |
| `table_description` | Healthcare context |
| `column_name` | Field name |
| `column_description` | Field description |
| `datatype` | VARCHAR, DATE, UUID, etc. |
| `nullable` | Yes / No |
| `is_pii` | PII flag |
| `phi_hipaa` | 🔴 HIPAA Safe Harbor flag |
| `sample_values` | Example values |
| `hl7_fhir_mapping` | e.g. `Patient.name.family` |

---

## How It Works

1. **Upload** — PDF pushed to `gs://bucket/input/`
2. **Batch OCR** — Document AI processes full PDF async, writes JSON to `gs://bucket/output/`
3. **Gemini** — Text split per table, each table inferred individually to avoid token limits
4. **CSV** — All tables flattened to a single output file

---

## Troubleshooting

| Error | Fix |
|---|---|
| `Processor not found` | Confirm `DOCAI_LOCATION=us` matches processor region |
| `No output files found` | Increase `POLL_INTERVAL` or check job status in GCP Console |
| `Publisher Model not found` | Confirm model string is `gemini-2.5-Pro` |
| `JSONDecodeError` | Per-table processing handles this — check table split logic |
| `403 on GCS` | Verify IAM roles on bucket for your service account |
