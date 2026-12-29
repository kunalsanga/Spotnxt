import csv

def generate_report():
    with open('competitor_meta_db_verification.csv', 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    report_lines = []
    report_lines.append("# Reconciliation Report")
    report_lines.append("| Company | DB Name | Status | Page ID | Active Ads | Collected Ads | Reason |")
    report_lines.append("|---|---|---|---|---|---|---|")

    mappings_to_fix = []
    not_found_list = []
    zero_ads_list = []

    for row in rows:
        company = row['Company']
        found = row['Found in Meta DB'] == 'YES'
        db_name = row['Matched Brand']
        page_id = row['Page ID']
        
        try:
            active_ads = int(row['Active Ads']) if row['Active Ads'] else 0
        except ValueError:
            active_ads = 0
            
        try:
            collected_ads = int(row['Collected Ads']) if row['Collected Ads'] else 0
        except ValueError:
            collected_ads = 0
            
        match_type = row['Match Type']

        status = ""
        reason = ""

        if not found:
            status = "NOT FOUND"
            reason = "No data in DB"
            not_found_list.append(company)
        elif active_ads == 0:
            status = "FOUND BUT ZERO ACTIVE ADS"
            reason = "No active ads running"
            zero_ads_list.append(company)
        elif match_type == "canonical / alias":
            status = "ALIAS MATCH"
            reason = f"Mapped to {db_name}"
            mappings_to_fix.append((company, db_name, page_id))
        else:
            status = "VERIFIED"
            reason = "Exact match"
            if company.lower() != db_name.lower() and db_name:
                 # Case difference might need mapping depending on frontend
                 if company != db_name:
                     mappings_to_fix.append((company, db_name, page_id))

        report_lines.append(f"| {company} | {db_name} | {status} | {page_id} | {active_ads} | {collected_ads} | {reason} |")

    with open('reconciliation_report.md', 'w', encoding='utf-8') as f:
        f.write('\n'.join(report_lines))

    print("Mappings to fix (Company -> DB Name):")
    for m in mappings_to_fix:
        print(f" - {m[0]} -> {m[1]} (Page ID: {m[2]})")
        
    print(f"\nTotal Mappings to fix: {len(mappings_to_fix)}")
    print(f"Not Found: {len(not_found_list)}")
    print(f"Zero Ads: {len(zero_ads_list)}")

if __name__ == "__main__":
    generate_report()
