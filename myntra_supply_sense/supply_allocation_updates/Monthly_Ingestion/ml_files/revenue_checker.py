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