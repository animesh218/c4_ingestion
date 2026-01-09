import os
import pandas as pd


def format_value(value, unit):
    """Formats a numeric value into a string with a unit suffix."""
    if pd.isna(value):
        return None
    if unit == "M":
        return f"{int(value)} ({value/1_000_000:.2f}M)"
    if unit == "Cr":
        return f"{int(value)} ({value/10_000_000:.2f}Cr)"
    return f"{value}"


def _find_column(df, candidates):
    """Return the first matching column name from candidates present in df (case-insensitive), or None."""
    cols = {c.lower(): c for c in df.columns}
    for cand in candidates:
        if cand.lower() in cols:
            return cols[cand.lower()]
    return None


def generate_detailed_analysis(folder_path, output_file_name="detailed_analysis.csv"):
    """Aggregate detailed analysis per property (property, BU, page, total_imps, revenue).

    Reads all CSVs in `folder_path` (skips `validation_summary.csv` and the output file),
    computes impressions and revenue per row depending on `price_type`, then groups by
    property/bu/page and saves the aggregated CSV to `folder_path`.
    """
    records = []

    for file_name in os.listdir(folder_path):
        if not file_name.endswith(".csv"):
            continue
        if file_name.lower() in {"validation_summary.csv", output_file_name.lower()}:
            continue

        file_path = os.path.join(folder_path, file_name)
        try:
            df = pd.read_csv(file_path)
        except Exception:
            continue

        # Normalize column names (preserve originals in mapping)
        df.columns = df.columns.astype(str).str.strip()

        # Find candidate column names
        prop_col = _find_column(df, ["property_name", "property", "site", "property name"]) or None
        bu_col = _find_column(df, ["bu", "business_unit", "business unit"])
        page_col = _find_column(df, ["page", "page_name", "page name", "page url"]) or None

        # Ensure expected numeric columns exist; create if missing
        for c in ["allocation", "impressions", "rate", "price_type"]:
            if c not in df.columns:
                df[c] = pd.NA

        # Normalize price_type
        df["price_type"] = df["price_type"].astype(str).str.strip().str.upper()

        # Coerce numeric columns
        df["allocation"] = pd.to_numeric(df["allocation"], errors="coerce").fillna(0)
        df["impressions"] = pd.to_numeric(df["impressions"], errors="coerce").fillna(0)
        df["rate"] = pd.to_numeric(df["rate"], errors="coerce").fillna(0)

        # Compute per-row imps and revenue
        def _row_imps(row):
            pt = row.get("price_type", "").upper()
            if pt == "CPM":
                return row.get("allocation", 0)
            if pt == "CPD":
                return row.get("impressions", 0) * row.get("allocation", 0)
            # For CPC and unknown types, treat allocation as proxy for impressions/clicks
            return row.get("allocation", 0)

        def _row_revenue(row):
            pt = row.get("price_type", "").upper()
            if pt == "CPM":
                return (row.get("allocation", 0) * row.get("rate", 0)) / 1000.0
            if pt == "CPD":
                return row.get("rate", 0) * row.get("allocation", 0)
            # CPC
            return row.get("allocation", 0) * row.get("rate", 0)

        df["_imps"] = df.apply(_row_imps, axis=1)
        df["_revenue"] = df.apply(_row_revenue, axis=1)

        # Build records for grouping
        for _, r in df.iterrows():
            prop = r.get(prop_col) if prop_col in df.columns else None
            bu = r.get(bu_col) if bu_col in df.columns else None
            page = r.get(page_col) if page_col in df.columns else None

            records.append({
                "property_name": prop,
                "bu": bu,
                "page": page,
                "impressions": r.get("_imps", 0),
                "revenue": r.get("_revenue", 0),
            })

    if not records:
        return pd.DataFrame(columns=["property_name", "bu", "page", "total_impressions", "total_revenue"])

    agg_df = pd.DataFrame.from_records(records)
    grouped = agg_df.groupby(["property_name", "bu", "page"], dropna=False, as_index=False).sum()
    # Rename to requested output names
    grouped = grouped.rename(columns={"impressions": "total_impressions", "revenue": "total_revenue"})

    # Save
    out_path = os.path.join(folder_path, output_file_name)
    grouped.to_csv(out_path, index=False)
    return grouped


def validate_processed_sheets(folder_path):
    results = []

    for file_name in os.listdir(folder_path):
        if not file_name.endswith(".csv"):
            continue

        # Skip the validation output file itself
        if file_name.lower() == "validation_summary.csv":
            continue

        file_path = os.path.join(folder_path, file_name)

        try:
            df = pd.read_csv(file_path)

            # Normalize column names
            df.columns = df.columns.astype(str).str.strip().str.lower()

            # Check if price_type column exists
            if "price_type" not in df.columns:
                results.append({
                    "file": file_name,
                    "price_type": None,
                    "total_impressions": None,
                    "total_revenue": None,
                    "status": "Missing price_type column"
                })
                continue

            # Normalize price_type values
            df["price_type"] = df["price_type"].astype(str).str.strip().str.upper()

            for price_type in df["price_type"].unique():
                if price_type not in ["CPM", "CPD", "CPC"]:
                    results.append({
                        "file": file_name,
                        "price_type": price_type,
                        "total_impressions": None,
                        "total_revenue": None,
                        "status": f"Invalid price_type: {price_type}"
                    })
                    continue

                # Required columns per price type
                if price_type == "CPM":
                    needed = {"allocation", "rate"}
                elif price_type == "CPD":
                    needed = {"impressions", "allocation", "rate"}
                else:  # CPC
                    needed = {"allocation", "rate"}

                # Check missing columns
                if not needed.issubset(df.columns):
                    results.append({
                        "file": file_name,
                        "price_type": price_type,
                        "total_impressions": None,
                        "total_revenue": None,
                        "status": f"Missing columns: {', '.join(needed - set(df.columns))}"
                    })
                    continue

                # Compute totals
                total_impressions = None
                total_revenue = None

                if price_type == "CPM":
                    total_impressions = df.loc[df["price_type"] == "CPM", "allocation"].sum()
                    total_revenue = (
                        df.loc[df["price_type"] == "CPM", "allocation"] *
                        df.loc[df["price_type"] == "CPM", "rate"]
                    ).sum() / 1000

                elif price_type == "CPD":
                    total_impressions = (
                        df.loc[df["price_type"] == "CPD", "impressions"] *
                        df.loc[df["price_type"] == "CPD", "allocation"]
                    ).sum()
                    total_revenue = (
                        df.loc[df["price_type"] == "CPD", "rate"] *
                        df.loc[df["price_type"] == "CPD", "allocation"]
                    ).sum()

                elif price_type == "CPC":
                    total_revenue = (
                        df.loc[df["price_type"] == "CPC", "allocation"] *
                        df.loc[df["price_type"] == "CPC", "rate"]
                    ).sum()

                # Format values
                formatted_impressions = format_value(total_impressions, "M")
                formatted_revenue = format_value(total_revenue, "Cr")

                results.append({
                    "file": file_name,
                    "price_type": price_type,
                    "total_impressions": formatted_impressions,
                    "total_revenue": formatted_revenue,
                    "status": "OK"
                })

        except Exception as e:
            results.append({
                "file": file_name,
                "price_type": None,
                "total_impressions": None,
                "total_revenue": None,
                "status": f"Error processing file: {e}"
            })

    return pd.DataFrame(results)


if __name__ == "__main__":
    folder = r"C:\voiro-f\ingestion_project\Monthly_Ingestion\data\output"

    # Avoid scientific notation
    pd.set_option("display.float_format", lambda x: "%.0f" % x)

    validation_df = validate_processed_sheets(folder)
    print(validation_df)

    # Save to the same folder, but excluded from next runs
    output_file = os.path.join(folder, "validation_summary.csv")
    validation_df.to_csv(output_file, index=False)
    print(f"\nValidation summary saved to {output_file}")

    # Generate detailed analysis per property and save
    try:
        detailed_df = generate_detailed_analysis(folder)
        detailed_out = os.path.join(folder, "detailed_analysis.csv")
        print(f"Detailed analysis saved to {detailed_out}")
    except Exception as e:
        print(f"Failed to generate detailed analysis: {e}")
        