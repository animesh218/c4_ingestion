import pandas as pd
import numpy as np
from datetime import datetime
import calendar
import os
import glob

def find_header_row(csv_file_path, max_rows_to_check=5):
    """Find the row containing column headers."""
    # Read first few rows without headers to inspect structure
    df_raw = pd.read_csv(csv_file_path, header=None, nrows=max_rows_to_check)
    
    # Expected column keywords
    expected_columns = ['start', 'end', 'event']
    
    for row_idx in range(len(df_raw)):
        row_values = df_raw.iloc[row_idx].astype(str).str.lower().str.strip()
        
        # Check if this row contains expected column names
        matches = 0
        for col_keyword in expected_columns:
            if any(col_keyword in str(val) for val in row_values if pd.notna(val)):
                matches += 1
        
        # If we found at least 2 of 3 expected columns, this is likely the header row
        if matches >= 2:
            return row_idx
    
    # If no clear header found, assume first row (default behavior)
    return 0

def process_event_data(csv_file_path, output_path=None, verbose=False):
    """Process event data from CSV file with automatic header detection."""
    
    # Find the header row
    header_row = find_header_row(csv_file_path)
    
    if verbose:
        print(f"Detected header row at index: {header_row}")
    
    # Read CSV with correct header row
    if header_row == 0:
        df = pd.read_csv(csv_file_path)
    else:
        df = pd.read_csv(csv_file_path, skiprows=header_row)
    
    # Clean column names (remove extra spaces, etc.)
    df.columns = df.columns.str.strip()
    
    if verbose:
        print("Original columns found:")
        print(df.columns.tolist())
        print("\nFirst few rows:")
        print(df.head())
    
    # Check if required columns exist and try to map them
    required_columns = ['Start date', 'End date', 'event']
    column_mapping = {}
    
    for col in df.columns:
        col_lower = col.lower().strip()
        if any(keyword in col_lower for keyword in ['start', 'begin']) and 'date' in col_lower:
            column_mapping[col] = 'Start date'
        elif any(keyword in col_lower for keyword in ['end', 'finish']) and 'date' in col_lower:
            column_mapping[col] = 'End date'
        elif 'event' in col_lower:
            column_mapping[col] = 'event'
    
    # Apply column mapping if needed
    if column_mapping:
        df = df.rename(columns=column_mapping)
        if verbose:
            print(f"Applied column mapping: {column_mapping}")
    
    # Verify we have required columns
    missing_columns = [col for col in required_columns if col not in df.columns]
    if missing_columns:
        raise ValueError(f"Missing required columns: {missing_columns}. Available columns: {df.columns.tolist()}")
    
    # Clean the dataframe - remove rows with invalid dates or TOTAL rows
    df_clean = df.copy()
    
    # Filter out TOTAL rows and other invalid entries
    df_clean = df_clean[~df_clean['event'].astype(str).str.contains('TOTAL|total', case=False, na=False)]
    df_clean = df_clean[~df_clean['Start date'].astype(str).str.contains('nan|NaN|None|TOTAL', case=False, na=False)]
    df_clean = df_clean[~df_clean['End date'].astype(str).str.contains('nan|NaN|None|TOTAL', case=False, na=False)]
    df_clean = df_clean[~(df_clean['Start date'].isna() | (df_clean['Start date'].astype(str).str.strip() == ''))]
    df_clean = df_clean[~(df_clean['End date'].isna() | (df_clean['End date'].astype(str).str.strip() == ''))]
    df_clean = df_clean[~df_clean['event'].isna()]
    df_clean = df_clean[~(df_clean['event'].astype(str).str.strip() == '')]
    df_clean = df_clean.dropna(subset=['Start date', 'End date'])

    if df_clean.empty:
        raise ValueError("No valid date entries found after cleaning.")

    # Parse dates - try multiple formats
    date_formats = ['%Y-%m-%d', '%d-%m-%Y', '%m/%d/%Y', '%d/%m/%Y', '%Y/%m/%d']
    
    for date_format in date_formats:
        try:
            df_clean['Start date'] = pd.to_datetime(df_clean['Start date'], format=date_format)
            df_clean['End date'] = pd.to_datetime(df_clean['End date'], format=date_format)
            if verbose:
                print(f"Successfully parsed dates with format: {date_format}")
            break
        except ValueError:
            continue
    else:
        # If no format worked, try automatic parsing
        try:
            df_clean['Start date'] = pd.to_datetime(df_clean['Start date'])
            df_clean['End date'] = pd.to_datetime(df_clean['End date'])
            if verbose:
                print("Used automatic date parsing")
        except ValueError:
            raise ValueError("Could not parse dates in any recognized format")

    # Get the month and year from first date
    first_date = df_clean['Start date'].min()
    last_date = df_clean['End date'].max()
    
    # Handle cases where data spans multiple months
    if first_date.month != last_date.month or first_date.year != last_date.year:
        # Use the full range from first to last date
        date_range = pd.date_range(start=first_date, end=last_date, freq='D')
        if verbose:
            print(f"Data spans from {first_date.strftime('%Y-%m-%d')} to {last_date.strftime('%Y-%m-%d')}")
    else:
        # Single month - use full month range
        month, year = first_date.month, first_date.year
        first_day = datetime(year, month, 1)
        last_day = datetime(year, month, calendar.monthrange(year, month)[1])
        date_range = pd.date_range(start=first_day, end=last_day, freq='D')
        if verbose:
            print(f"Processing {calendar.month_name[month]} {year}")

    # Create date to event mapping
    date_event_mapping = {}
    for _, row in df_clean.iterrows():
        event_dates = pd.date_range(start=row['Start date'], end=row['End date'], freq='D')
        event_name = row['event']
        
        for date in event_dates:
            date_event_mapping[date] = event_name

    # Find default event for unmapped dates
    # Look for blank rows or use the most common event
    default_event = "No Event"  # Default fallback
    
    # Try to find blank rows first (original logic)
    blank_rows = df[(df['Start date'].isna() | (df['Start date'].astype(str).str.strip() == '')) & 
                    (df['End date'].isna() | (df['End date'].astype(str).str.strip() == ''))]
    blank_rows = blank_rows[~blank_rows['event'].isna()]
    blank_rows = blank_rows[~(blank_rows['event'].astype(str).str.strip() == '')]
    blank_rows = blank_rows[~blank_rows['event'].astype(str).str.contains('TOTAL|total', case=False, na=False)]
    
    if not blank_rows.empty:
        default_event = blank_rows.iloc[0]['event']
        if verbose:
            print(f"Found default event from blank rows: '{default_event}'")
    else:
        # If no blank rows, check if all dates are covered
        covered_dates = set(date_event_mapping.keys())
        all_dates = set(date_range)
        uncovered_dates = all_dates - covered_dates
        uncovered_dates = set(date_range) - set(date_event_mapping.keys())
        if uncovered_dates and verbose:
            print(f"{len(uncovered_dates)} dates not mapped to any event, and will be skipped.")

        # if uncovered_dates:
        #     if verbose:
        #         print(f"Warning: {len(uncovered_dates)} dates not covered by events. Using default: '{default_event}'")
        else:
            if verbose:
                print("All dates are covered by events")

    # Generate result for all days in the range
    # result_data = []
    # for date in date_range:
    #     event = date_event_mapping.get(date, default_event)
    #     result_data.append({'date': date.strftime('%Y-%m-%d'), 'event': event})

    # Generate result ONLY for dates explicitly covered
    result_data = []
    for date, event in sorted(date_event_mapping.items()):
        result_data.append({'date': date.strftime('%Y-%m-%d'), 'event': event})


    result_df = pd.DataFrame(result_data)

    # Validation
    total_row = df[df['event'].astype(str).str.upper() == 'TOTAL']
    expected_total = None
    if not total_row.empty:
        # Try different column names for total days
        for col in ['# of Days', 'Days', 'Total Days', 'Number of Days']:
            if col in total_row.columns:
                try:
                    expected_total = int(total_row.iloc[0][col])
                    break
                except (ValueError, TypeError):
                    continue
    
    actual_total = len(result_df)
    expected_days = len(date_range)

    if expected_total is not None and expected_total != expected_days:
        print(f"Warning: Expected total from CSV ({expected_total}) != actual date range ({expected_days})")

    if actual_total != expected_days:
        if verbose:
            print(f"Warning: Generated entries ({actual_total}) != expected days in range ({expected_days})")
            print("This is normal if not all dates have events assigned.")

    if verbose:
        print(f"\nProcessed date range: {len(result_df)} days")
        if default_event != "No Event":
            print(f"Default event for unassigned dates: '{default_event}'")
        print("Validation passed")

    if output_path:
        result_df.to_csv(output_path, index=False)
        if verbose:
            print(f"\nResults saved to '{output_path}'")

    return result_df


def find_csv_files(directory="."):
    """Find CSV files in directory, excluding processed ones."""
    return [f for f in glob.glob(os.path.join(directory, "*.csv")) if not f.endswith('processed_events_full.csv')]


def main():
    csv_file = r"C:\voiro-f\ingestion_project\Monthly_Ingestion\data\extract_data\formatted\calendar.csv"
    
    if not os.path.exists(csv_file):
        current_dir = os.getcwd()
        csv_files = find_csv_files(current_dir)
        if not csv_files:
            print(f"Default file not found: {csv_file}")
            print("No CSV files found in current directory.")
            return
        csv_file = csv_files[0]
        print(f"Using alternative file: {csv_file}")

    print(f"Processing file: {csv_file}")

    try:
        processed_df = process_event_data(csv_file, verbose=True)
        
        # # Create a backup before overwriting
        # backup_file = csv_file.replace('.csv', '_backup.csv')
        # if os.path.exists(csv_file):
        #     import shutil
        #     shutil.copy2(csv_file, backup_file)
        #     print(f"Backup created: {backup_file}")
        
        processed_df.to_csv(csv_file, index=False)

        print("\nEvent Summary:")
        event_counts = processed_df['event'].value_counts()
        for event, count in event_counts.items():
            print(f"  {event}: {count} days")

        print(f"\nOriginal file replaced: {csv_file}")
        print(f"Total days processed: {len(processed_df)}")

    except FileNotFoundError:
        print(f"Error: File '{csv_file}' not found")
    except Exception as e:
        print(f"Error: {str(e)}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()