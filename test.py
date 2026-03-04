from main import process_pdf

# ── Change this to your uploaded PDF filename ─────────────────────────────────
PDF_FILE   = "input.pdf"   
OUTPUT_CSV = "output_data_dictionary.csv"
# ─────────────────────────────────────────────────────────────────────────────

tables, csv_content = process_pdf(PDF_FILE, OUTPUT_CSV)

# Print preview
print("\n📋 Preview:")
print("-" * 60)
for table in tables:
    print(f"\nTable : {table['table_name']}")
    print(f"Desc  : {table['table_description']}")
    print(f"{'Column':<28} {'Type':<18} {'PHI?'}")
    print("-" * 60)
    for col in table["columns"]:
        flag = "🔴 PHI" if col.get("phi_hipaa") == "Yes" else ""
        print(f"  {col['column_name']:<26} {col['datatype']:<18} {flag}")

