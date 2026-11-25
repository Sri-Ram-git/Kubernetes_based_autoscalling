import docx

doc = docx.Document("KUBEPILOT_EXPERIMENTAL_EVALUATION_REPORT.docx")
print("Total paragraphs:", len(doc.paragraphs))
print("Total tables:", len(doc.tables))

for i, table in enumerate(doc.tables):
    header = [cell.text.strip().replace('\n', ' ') for cell in table.rows[0].cells]
    print(f"Table {i}: cols={len(table.columns)}, rows={len(table.rows)}, header={header[:4]}")
