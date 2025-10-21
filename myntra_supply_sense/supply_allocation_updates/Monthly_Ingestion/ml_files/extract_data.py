# NEW IMPORTS for Google API authentication
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from googleapiclient.errors import HttpError

import requests
import pandas as pd
import os
import re
from io import BytesIO

# MODIFIED FUNCTION: Uses Google Service Account instead of public URL
def download_google_sheet_xlsx(sheet_url, save_path, service_account_file, verbose=False):
    """Download Google Sheet as XLSX using a service account"""
    try:
        if '/d/' in sheet_url:
            sheet_id = sheet_url.split('/d/')[1].split('/')[0]
        else:
            raise ValueError("Invalid Google Sheets URL format")

        # Define the scopes needed. Read-only is sufficient for downloading.
        SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly', 'https://www.googleapis.com/auth/drive.readonly']

        # Authenticate using the service account's JSON key file
        creds = Credentials.from_service_account_file(service_account_file, scopes=SCOPES)
        
        # Build the Google Drive service object
        service = build('drive', 'v3', credentials=creds)

        # Use the Drive API's 'export_media' method to download the sheet as XLSX
        request = service.files().export_media(
            fileId=sheet_id,
            mimeType='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

        # Download the file content into a memory buffer
        fh = BytesIO()
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            status, done = downloader.next_chunk()
            if verbose:
                print(f"Downloading {sheet_id}: {int(status.progress() * 100)}%.")

        # Write the downloaded content from the buffer to the save path
        with open(save_path, 'wb') as f:
            f.write(fh.getvalue())
        
        if verbose:
            print(f"✓ Authenticated and downloaded XLSX to {save_path}")

    except HttpError as error:
        print(f"✗ An API error occurred: {error}")
        print("  - Did you enable the Google Drive API in your GCP project?")
        print("  - Did you share the Google Sheet with the service account email?")
        raise error
    except Exception as e:
        print(f"✗ An unexpected error occurred during download: {e}")
        raise e

# --- No changes needed for the functions below this line ---
# --- (find_sheets_by_pattern, clean_dataframe_smart, etc.) ---
def find_sheets_by_pattern(xls, patterns, verbose=False):
    """
    Find sheets that match specific patterns.
    
    Args:
        xls: pandas ExcelFile object
        patterns: list of strings or regex patterns to match sheet names
        verbose: bool, whether to print detailed matching info
    
    Returns:
        list: matched sheet names
    """
    matched_sheets = []
    available_sheets = xls.sheet_names
    
    if verbose:
        print(f"Available sheets: {available_sheets}")
    
    for pattern in patterns:
        if pattern.startswith('regex:'):
            # Handle regex patterns
            regex_pattern = pattern[6:]  # Remove 'regex:' prefix
            for sheet_name in available_sheets:
                if re.match(regex_pattern, sheet_name, re.IGNORECASE):
                    if sheet_name not in matched_sheets:
                        matched_sheets.append(sheet_name)
                        if verbose:
                            print(f"✓ Found sheet matching pattern '{regex_pattern}': {sheet_name}")
        elif '*' in pattern:
            # Handle wildcard patterns
            regex_pattern = pattern.replace('*', '.*')
            for sheet_name in available_sheets:
                if re.match(regex_pattern, sheet_name, re.IGNORECASE):
                    if sheet_name not in matched_sheets:
                        matched_sheets.append(sheet_name)
                        if verbose:
                            print(f"✓ Found sheet matching wildcard '{pattern}': {sheet_name}")
        else:
            # Handle exact matches
            for sheet_name in available_sheets:
                if sheet_name.lower() == pattern.lower():
                    if sheet_name not in matched_sheets:
                        matched_sheets.append(sheet_name)
                        if verbose:
                            print(f"✓ Found exact match for '{pattern}': {sheet_name}")
    
    return matched_sheets

def clean_dataframe_smart(df):
    """
    Smart cleaning of DataFrame to remove empty rows and columns more effectively
    """
    if df.empty:
        return df
    
    # Remove completely empty rows (all NaN or empty strings)
    empty_rows_mask = df.isnull().all(axis=1) | df.eq('').all(axis=1)
    whitespace_rows_mask = df.apply(lambda row: row.astype(str).str.strip().eq('').all(), axis=1)
    rows_to_remove = empty_rows_mask | whitespace_rows_mask
    df = df.loc[~rows_to_remove].reset_index(drop=True)
    
    # Remove completely empty columns (all NaN or empty strings)
    empty_cols_mask = df.isnull().all(axis=0) | df.eq('').all(axis=0)
    whitespace_cols_mask = df.apply(lambda col: col.astype(str).str.strip().eq('').all(), axis=0)
    cols_to_remove = empty_cols_mask | whitespace_cols_mask
    df = df.loc[:, ~cols_to_remove]
    
    # Reset column names to be sequential starting from 0
    if not df.empty:
        df.columns = range(len(df.columns))
    
    return df

def find_actual_data_boundaries(df):
    """
    Find the actual boundaries of data in the DataFrame, ignoring empty cells
    """
    if df.empty:
        return df
    
    # Convert everything to string and strip whitespace for analysis
    df_str = df.astype(str).apply(lambda x: x.str.strip())
    
    # Find rows that have actual data (not just 'nan' or empty strings)
    non_empty_rows = ~(df_str.eq('nan').all(axis=1) | df_str.eq('').all(axis=1))
    
    # Find columns that have actual data
    non_empty_cols = ~(df_str.eq('nan').all(axis=0) | df_str.eq('').all(axis=0))
    
    if non_empty_rows.any() and non_empty_cols.any():
        # Get the actual data boundaries
        first_row = non_empty_rows.idxmax()
        last_row = non_empty_rows[::-1].idxmax()
        first_col = non_empty_cols.idxmax()
        last_col = non_empty_cols[::-1].idxmax()
        
        # Extract only the data within boundaries
        df_trimmed = df.iloc[first_row:last_row+1, first_col:last_col+1].copy()
        df_trimmed = df_trimmed.reset_index(drop=True)
        df_trimmed.columns = range(len(df_trimmed.columns))
        
        return df_trimmed
    
    return pd.DataFrame()  # Return empty DataFrame if no data found

def extract_sheets_from_xlsx(xlsx_path, sheets_to_extract, output_dir, verbose=False):
    """Extract specific sheets from XLSX file and save as CSV with improved cleaning"""
    os.makedirs(output_dir, exist_ok=True)
    xls = pd.ExcelFile(xlsx_path)
    extracted_files = []

    # Find all sheets that match the patterns
    matched_sheets = find_sheets_by_pattern(xls, sheets_to_extract, verbose)
    
    if not matched_sheets:
        if verbose:
            print("⚠ No sheets found matching the specified patterns.")
        return extracted_files

    for sheet_name in matched_sheets:
        try:
            # Read with header=None to preserve all data
            df = pd.read_excel(xls, sheet_name=sheet_name, header=None)
            
            if verbose:
                print(f"Processing sheet '{sheet_name}': Initial size {df.shape}")

            # Replace NaNs with empty strings for easier processing
            df = df.fillna('')

            # Convert date-like columns to string in YYYY-MM-DD format
            for col in df.columns:
                if pd.api.types.is_datetime64_any_dtype(df[col]):
                    df[col] = df[col].dt.strftime('%Y-%m-%d')

            # Find actual data boundaries and trim
            df_trimmed = find_actual_data_boundaries(df)
            
            if df_trimmed.empty:
                if verbose:
                    print(f"⚠ Sheet '{sheet_name}' appears to be empty after trimming")
                continue
            
            # Apply smart cleaning
            df_cleaned = clean_dataframe_smart(df_trimmed)
            
            if df_cleaned.empty:
                if verbose:
                    print(f"⚠ Sheet '{sheet_name}' is empty after cleaning")
                continue

            if verbose:
                print(f"Sheet '{sheet_name}': Final size after cleaning {df_cleaned.shape}")
            
            # Clean sheet name for file naming (remove special characters)
            clean_sheet_name = re.sub(r'[<>:"/\\|?*]', '_', sheet_name)
            output_path = os.path.join(output_dir, f"{clean_sheet_name}.csv")
            
            # Save without index and header to avoid "Unnamed" columns
            df_cleaned.to_csv(output_path, index=False, header=False, encoding='utf-8')
            extracted_files.append(output_path)
            
        except Exception as e:
            print(f"✗ Error processing sheet '{sheet_name}': {e}")
    
    return extracted_files

def convert_datetime_to_date(file_path, output_file_path, verbose=False):
    """
    Convert all date formats in a file to standardized YYYY-MM-DD format with strict mapping.
    Handles multiple formats including incomplete datetime stamps.
    """
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # Keep track of conversions for debugging
        conversions_made = 0

        # Pattern 1: YYYY-MM-DD HH:MM:SS → YYYY-MM-DD (standard datetime)
        pattern1 = r'(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}'
        matches = re.findall(pattern1, content)
        if matches:
            conversions_made += len(matches)
            if verbose:
                print(f"  Found {len(matches)} standard datetime formats (YYYY-MM-DD HH:MM:SS)")
        content = re.sub(pattern1, r'\1', content)
        
        # Pattern 2: YYYY-MM-DD HH:MM:S → YYYY-MM-DD (single digit seconds)
        pattern2 = r'(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d'
        matches = re.findall(pattern2, content)
        if matches:
            conversions_made += len(matches)
            if verbose:
                print(f"  Found {len(matches)} datetime formats with single digit seconds (YYYY-MM-DD HH:MM:S)")
        content = re.sub(pattern2, r'\1', content)
        
        # Pattern 3: YYYY-MM-DD HH:MM → YYYY-MM-DD (no seconds)
        pattern3 = r'(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}'
        matches = re.findall(pattern3, content)
        if matches:
            conversions_made += len(matches)
            if verbose:
                print(f"  Found {len(matches)} datetime formats without seconds (YYYY-MM-DD HH:MM)")
        content = re.sub(pattern3, r'\1', content)
        
        # Pattern 4: YYYY-MM-DD HH:MM:SS.mmm → YYYY-MM-DD (with milliseconds)
        pattern4 = r'(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\.\d+'
        matches = re.findall(pattern4, content)
        if matches:
            conversions_made += len(matches)
            if verbose:
                print(f"  Found {len(matches)} datetime formats with milliseconds")
        content = re.sub(pattern4, r'\1', content)
        
        # Pattern 5: DD/MM/YYYY → YYYY-MM-DD (European format)
        pattern5 = r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b'
        matches = re.findall(pattern5, content)
        if matches:
            conversions_made += len(matches)
            if verbose:
                print(f"  Found {len(matches)} European date formats (DD/MM/YYYY)")
        content = re.sub(pattern5, 
                        lambda m: f"{m.group(3)}-{m.group(2).zfill(2)}-{m.group(1).zfill(2)}", 
                        content)
        
        # Pattern 6: MM/DD/YYYY → YYYY-MM-DD (American format - be careful with ambiguous dates)
        pattern6 = r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b'
        # This pattern might conflict with pattern 5, so we'll handle it differently
        # Only convert if month > 12 (clearly MM/DD format)
        def american_date_converter(match):
            month, day, year = match.groups()
            if int(month) > 12:  # Clearly American format
                return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
            else:
                # Ambiguous - assume European format (DD/MM/YYYY) already handled
                return match.group(0)
        
        # Pattern 7: DD-MM-YYYY → YYYY-MM-DD
        pattern7 = r'\b(\d{1,2})-(\d{1,2})-(\d{4})\b'
        matches = re.findall(pattern7, content)
        if matches:
            conversions_made += len(matches)
            if verbose:
                print(f"  Found {len(matches)} dash-separated date formats (DD-MM-YYYY)")
        content = re.sub(pattern7, 
                        lambda m: f"{m.group(3)}-{m.group(2).zfill(2)}-{m.group(1).zfill(2)}", 
                        content)
        
        # Pattern 8: YYYY/MM/DD → YYYY-MM-DD
        pattern8 = r'\b(\d{4})/(\d{1,2})/(\d{1,2})\b'
        matches = re.findall(pattern8, content)
        if matches:
            conversions_made += len(matches)
            if verbose:
                print(f"  Found {len(matches)} slash-separated ISO formats (YYYY/MM/DD)")
        content = re.sub(pattern8, 
                        lambda m: f"{m.group(1)}-{m.group(2).zfill(2)}-{m.group(3).zfill(2)}", 
                        content)
        
        # Pattern 9: DD.MM.YYYY → YYYY-MM-DD
        pattern9 = r'\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b'
        matches = re.findall(pattern9, content)
        if matches:
            conversions_made += len(matches)
            if verbose:
                print(f"  Found {len(matches)} dot-separated date formats (DD.MM.YYYY)")
        content = re.sub(pattern9, 
                        lambda m: f"{m.group(3)}-{m.group(2).zfill(2)}-{m.group(1).zfill(2)}", 
                        content)
        
        # Pattern 10: YYYY.MM.DD → YYYY-MM-DD
        pattern10 = r'\b(\d{4})\.(\d{1,2})\.(\d{1,2})\b'
        matches = re.findall(pattern10, content)
        if matches:
            conversions_made += len(matches)
            if verbose:
                print(f"  Found {len(matches)} dot-separated ISO formats (YYYY.MM.DD)")
        content = re.sub(pattern10, 
                        lambda m: f"{m.group(1)}-{m.group(2).zfill(2)}-{m.group(3).zfill(2)}", 
                        content)

        # Write the converted content
        with open(output_file_path, 'w', encoding='utf-8') as f:
            f.write(content)

        if verbose and conversions_made > 0:
            print(f"✔ Converted {conversions_made} date formats to YYYY-MM-DD in: {output_file_path}")
        elif verbose:
            print(f"✔ No date conversions needed in: {output_file_path}")
        
        return True

    except Exception as e:
        if verbose:
            print(f"Error processing {file_path}: {e}")
        return False

def process_all_csv_files(output_dir, verbose=False):
    """Process all CSV files in the output directory to standardize date formats"""
    if verbose:
        print("\n--- Step 3: Standardizing all date formats to YYYY-MM-DD ---")
    
    csv_files = [f for f in os.listdir(output_dir) if f.endswith('.csv')]
    
    if not csv_files:
        if verbose:
            print("No CSV files found to process.")
        return
    
    processed_count = 0
    
    for csv_file in csv_files:
        file_path = os.path.join(output_dir, csv_file)
        if verbose:
            print(f"\nProcessing: {csv_file}")
        
        # Create output path (overwrite the original file)
        output_path = file_path
        
        if convert_datetime_to_date(file_path, output_path, verbose):
            processed_count += 1
    
    if verbose:
        print(f"\n✓ Successfully processed {processed_count} CSV files")

def clean_csv_smart(file_path, output_path=None):
    """
    Drop empty rows/cols and fix column naming issues.

    Args:
        file_path (str): Path to input CSV.
        output_path (str, optional): Path to save cleaned CSV. If None, no file is written.

    Returns:
        pd.DataFrame: Cleaned DataFrame.
    """
    # Read CSV without headers to avoid "Unnamed" issues
    df = pd.read_csv(file_path, header=None)

    # Apply smart cleaning
    df = clean_dataframe_smart(df)

    if output_path and not df.empty:
        # Save without headers to avoid "Unnamed" columns
        df.to_csv(output_path, index=False, header=False)

    return df

def smart_clean_all_csv_files(output_dir, verbose=False):
    """Smart clean all CSV files in the output directory"""
    if verbose:
        print("\n--- Step 4: Smart cleaning CSV files ---")
    
    csv_files = [f for f in os.listdir(output_dir) if f.endswith('.csv')]
    
    if not csv_files:
        if verbose:
            print("No CSV files found to clean.")
        return
    
    cleaned_count = 0
    for csv_file in csv_files:
        file_path = os.path.join(output_dir, csv_file)
        
        try:
            # Clean the CSV file (overwrite the original)
            cleaned_df = clean_csv_smart(file_path, file_path)
            if not cleaned_df.empty:
                if verbose:
                    print(f"✔ Smart cleaned: {csv_file} ({len(cleaned_df)} rows, {len(cleaned_df.columns)} columns)")
                cleaned_count += 1
            else:
                if verbose:
                    print(f"⚠ {csv_file} became empty after cleaning")
        except Exception as e:
            print(f"✗ Error cleaning {csv_file}: {e}")
    
    if verbose:
        print(f"\n✓ Successfully smart cleaned {cleaned_count} CSV files")
    print(f"\n✓ Successfully smart cleaned {cleaned_count} CSV files")
    
# MODIFIED FUNCTION: Accepts service account file path
def process_single_sheet(sheet_url, output_dir, sheets_to_extract, service_account_file):
    """Process a single Google Sheet"""
    extracted_files = []
    temp_file = None
    
    try:
        # Create a temporary file name for this sheet
        sheet_id = sheet_url.split('/d/')[1].split('/')[0]
        temp_file = f"temp_{sheet_id}.xlsx"
        
        print(f"Processing sheet: {sheet_url}")
        # Pass the service account file to the download function
        download_google_sheet_xlsx(sheet_url, temp_file, service_account_file, verbose=True)
        
        # Extract sheets to CSV files
        extracted_files = extract_sheets_from_xlsx(temp_file, sheets_to_extract, output_dir, verbose=True)
        
    except Exception as e:
        print(f"Error during extraction from {sheet_url}: {e}")
    
    # Always try to clean up temporary file, but don't fail if we can't
    if temp_file and os.path.exists(temp_file):
        try:
            os.remove(temp_file)
            print(f"✓ Cleaned up temporary file: {temp_file}")
        except Exception as cleanup_error:
            print(f"⚠ Could not delete temporary file {temp_file}: {cleanup_error}")
            print("  This is usually safe to ignore - the file will be overwritten next time.")
    
    return extracted_files

def validate_date_conversions(output_dir):
    """Validate that all dates are in YYYY-MM-DD format"""
    print("\n--- Step 5: Validating date formats ---")
    
    csv_files = [f for f in os.listdir(output_dir) if f.endswith('.csv')]
    date_pattern = r'\d{4}-\d{2}-\d{2}'
    invalid_date_patterns = [
        r'\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}',  # Still has time
        r'\d{1,2}/\d{1,2}/\d{4}',            # Still has slashes
        r'\d{1,2}-\d{1,2}-\d{4}',            # DD-MM-YYYY format
        r'\d{1,2}\.\d{1,2}\./d{4}',          # Still has dots
    ]
    
    for csv_file in csv_files:
        file_path = os.path.join(output_dir, csv_file)
        
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Check for valid dates
            valid_dates = re.findall(date_pattern, content)
            
            # Check for invalid date patterns
            invalid_found = False
            for pattern in invalid_date_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    print(f"⚠ Found {len(matches)} unconverted dates in {csv_file}: {matches[:3]}...")
                    invalid_found = True
            
            if not invalid_found and valid_dates:
                print(f"✓ All dates properly formatted in {csv_file} ({len(valid_dates)} dates)")
            elif not valid_dates:
                print(f"- No dates found in {csv_file}")
                
        except Exception as e:
            print(f"✗ Error validating {csv_file}: {e}")

def main():
    """Main function to run the complete process"""

    # IMPORTANT: Define path to your service account JSON key file
    SERVICE_ACCOUNT_FILE = r"C:\voiro-f\impstad - Copy (2)\credentials\service-account-key.json"

    sheet_urls = [
        "https://docs.google.com/spreadsheets/d/1rCr60gsHelTG9y_zMrvP3RIAOjLROF77gRF6sfFSsNI/edit?usp=sharing",
        "https://docs.google.com/spreadsheets/d/14JDO56zkEqtmr2WsaEYuQQfztq8jgMWcGZR9Hkqzci0/edit?gid=0#gid=0"
    ]
    output_dir = r"C:\voiro-f\ingestion_project\Monthly_Ingestion\data\extract_data\formatted"
    
    sheets_to_extract = [
        "calendar", "beauty", "fixed_property", "plasdb", "hp_targeting",
        "category", "hpmpwp", "ratecard", "allocation", "target_*", "property","BU Mapping"
    ]

    print("=== Google Sheets Extractor with Service Account Authentication ===")
    
    # Check if the credentials file exists before starting
    if not os.path.exists(SERVICE_ACCOUNT_FILE):
        print(f"✗ ERROR: Service account file not found at '{SERVICE_ACCOUNT_FILE}'")
        print("  Please update the SERVICE_ACCOUNT_FILE variable with the correct path.")
        return
        
    os.makedirs(output_dir, exist_ok=True)
    
    all_extracted_files = []
    
    for i, sheet_url in enumerate(sheet_urls, 1):
        print(f"\n--- Processing Sheet {i}/{len(sheet_urls)} ---")
        # Pass the service account file path to the processing function
        extracted_files = process_single_sheet(sheet_url, output_dir, sheets_to_extract, SERVICE_ACCOUNT_FILE)
        all_extracted_files.extend(extracted_files)
        print(f"Files extracted from this sheet: {len(extracted_files)}")
    
    print(f"\nTotal files extracted across all sheets: {len(all_extracted_files)}")
    
    existing_csv_files = [f for f in os.listdir(output_dir) if f.endswith('.csv')]
    print(f"CSV files found in directory: {len(existing_csv_files)}")
    
    if existing_csv_files:
        process_all_csv_files(output_dir, verbose=True)
        smart_clean_all_csv_files(output_dir, verbose=True)
        validate_date_conversions(output_dir)
    else:
        print("No CSV files found in directory, skipping further processing.")

    print(f"\n=== Process completed successfully! ===")
    
    # Final cleanup of any temp files that might be left over
    temp_files = [f for f in os.listdir('.') if f.startswith('temp_') and f.endswith('.xlsx')]
    if temp_files:
        print("\nCleaning up remaining temporary files...")
        for temp_file in temp_files:
            try:
                os.remove(temp_file)
                print(f"✓ Removed {temp_file}")
            except Exception as e:
                print(f"⚠ Could not remove {temp_file}: {e}")
                
if __name__ == "__main__":
    main()